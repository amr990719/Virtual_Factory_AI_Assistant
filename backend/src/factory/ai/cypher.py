"""Checks a generated Cypher query before anything runs it. Rejects rather than repairs.

It parses a small grammar, and what the grammar doesn't know is rejected. The rules, in
docs/adr/0018-generated-cypher.md:

- One statement, no comments, no backticks, no backslashes, no parameters except `$run_id`.
- Clauses: MATCH, OPTIONAL MATCH, WHERE, WITH, RETURN, ORDER BY, LIMIT, UNWIND. Nothing that
  writes, calls procedures, loads files, administers or opens a subquery.
- Only known labels and relationship types. A node is introduced with a label, so that the next
  rule can be checked: every node with a run label carries `run_id: $run_id` in its pattern.
- Patterns are plain nodes and relationships: no inline WHERE, no quantifiers, no path selectors,
  and only simple values in their property maps. Paths in one scope are connected.
- Functions from a short list, none with a namespace. Variable-length paths only along topology
  relationships, with an upper bound.
- A step between two nodes of known labels must be one that the graph has (`ENDPOINTS`), in the
  written direction: a query that can only find nothing is refused and the model told why.
  FEEDS needs a direction, because upstream and downstream are both machines.
- The final LIMIT is forced down to one more than the row cap, or added, so that a cut-off shows.
- Bounded work: nothing gathers rows into a list or matches a regular expression, and no clause
  may handle more than `MAX_WORK` values per row. So a row stays small whatever the graph holds.

Then `run_generated` asks EXPLAIN for the query type, which must be read-only, and runs it with a
timeout and a row cap in a transaction that it always rolls back.
"""

import asyncio
import contextlib
import re
from dataclasses import dataclass, field
from typing import Any, LiteralString

from neo4j import READ_ACCESS, AsyncDriver
from neo4j.exceptions import DriverError, Neo4jError

from factory.graph.projector import DATABASE
from factory.graph.queries import QUERY_TIMEOUT_S, GraphUnavailable
from factory.graph.schema import MARKER_LABEL, RUN_LABELS, TOPOLOGY_LABELS

ROW_CAP = 50
MAX_HOPS = 10
MAX_CYPHER_CHARS = 2000
MAX_DEPTH = 25
MAX_LIST, MAX_TEXT = 100, 500  # what one returned value may hold
# Values that a clause may handle for one row, counted from above. Neo4j can't interrupt a single
# expression, and the driver decodes a row on the event loop that the simulation runs on.
MAX_WORK = 2000
PROPERTY_WORK, NODE_WORK, PATH_WORK = 2, 20, 400  # a path has several nodes and relationships
CHARS_PER_VALUE = 10
CLIENT_TIMEOUT_S = 2 * QUERY_TIMEOUT_S

TOPOLOGY_TYPES = frozenset(
    {"LOCATED_IN", "PART_OF", "HAS_COMPONENT", "CAN_FAIL_WITH", "MONITORS", "RESPONSIBLE_FOR",
     "FEEDS"}
)  # fmt: skip
RUN_TYPES = frozenset(
    {"STATE_OF", "IN_RUN", "AFFECTS", "RAISED_BY", "SUSPECTED_CAUSE", "TARGETS", "TRIGGERED_BY",
     "FOR_MACHINE", "ASSIGNED_TO", "ADDRESSES", "CONFIRMED_CAUSE", "REPAIRS"}
)  # fmt: skip
LABELS = frozenset(TOPOLOGY_LABELS) | frozenset(RUN_LABELS)
# Relationship type → (start label, end label), as the projector writes them and GRAPH_SCHEMA in
# ai/llm.py describes them. tests/test_ai_graph_truth.py compares it with a projected graph.
ENDPOINTS: dict[str, frozenset[tuple[str, str]]] = {
    "LOCATED_IN": frozenset({("Machine", "Area")}),
    "PART_OF": frozenset({("Area", "Factory")}),
    "HAS_COMPONENT": frozenset({("Machine", "Component")}),
    "CAN_FAIL_WITH": frozenset({("Component", "FailureMode")}),
    "MONITORS": frozenset({("Sensor", "Machine")}),
    "RESPONSIBLE_FOR": frozenset({("Engineer", "Machine")}),
    "FEEDS": frozenset({("Machine", "Machine")}),
    "STATE_OF": frozenset({("MachineState", "Machine")}),
    "IN_RUN": frozenset(
        (label, "SimulationRun")
        for label in ("MachineState", "Alert", "ControlAction", "WorkOrder")
    ),
    "AFFECTS": frozenset({("Alert", "Machine")}),
    "RAISED_BY": frozenset({("Alert", "Sensor")}),
    "SUSPECTED_CAUSE": frozenset({("Alert", "FailureMode")}),
    "TARGETS": frozenset({("ControlAction", "Machine")}),
    "TRIGGERED_BY": frozenset({("ControlAction", "Alert")}),
    "FOR_MACHINE": frozenset({("WorkOrder", "Machine")}),
    "ASSIGNED_TO": frozenset({("WorkOrder", "Engineer")}),
    "ADDRESSES": frozenset({("WorkOrder", "Alert")}),
    "CONFIRMED_CAUSE": frozenset({("WorkOrder", "FailureMode")}),
    "REPAIRS": frozenset({("WorkOrder", "Component")}),
}

CLAUSES = frozenset(
    {"MATCH", "OPTIONAL", "WHERE", "WITH", "RETURN", "ORDER", "BY", "LIMIT", "UNWIND"}
)
EXPRESSION_WORDS = frozenset(
    {"AND", "OR", "XOR", "NOT", "IN", "IS", "NULL", "AS", "DISTINCT", "ASC", "ASCENDING", "DESC",
     "DESCENDING", "CASE", "WHEN", "THEN", "ELSE", "END", "STARTS", "ENDS", "CONTAINS", "TRUE",
     "FALSE"}
)  # fmt: skip
FORBIDDEN = frozenset(
    {"CREATE", "MERGE", "DELETE", "DETACH", "SET", "REMOVE", "CALL", "LOAD", "CSV", "FOREACH",
     "USE", "UNION", "FINISH", "SHOW", "TERMINATE", "GRANT", "DENY", "REVOKE", "DROP", "ALTER",
     "START", "STOP", "ENABLE", "RENAME", "YIELD", "EXPLAIN", "PROFILE", "CYPHER", "USING",
     "PERIODIC", "COMMIT", "TRANSACTIONS", "INDEX", "CONSTRAINT", "DATABASE", "DATABASES",
     "ALIAS", "USER", "USERS", "ROLE", "ROLES", "PRIVILEGE", "PRIVILEGES", "FILTER", "LET",
     "NEXT", "INSERT", "SKIP", "OFFSET", "EXISTS", "COLLECT", "COUNT", "SHORTESTPATH",
     "ALLSHORTESTPATHS", "ANY", "SHORTEST", "REPEATABLE", "DIFFERENT", "GRAPH", "SERVER",
     "SERVERS", "IMPORT", "LOOKUP", "EXECUTE", "PROCEDURE", "PROCEDURES", "FUNCTION",
     "FUNCTIONS"}
)  # fmt: skip
# Callable functions. `count` and `any` are also keywords of subqueries and paths: they are only
# allowed directly before "(". What can make a value much larger than its arguments is missing:
# `collect`, `replace`, `split`.
FUNCTIONS = frozenset(
    {"count", "min", "max", "avg", "sum", "size", "coalesce", "tostring", "tointeger",
     "tofloat", "toboolean", "round", "abs", "ceil", "floor", "labels", "type", "keys",
     "properties", "head", "last", "tail", "length", "startnode", "endnode", "tolower",
     "toupper", "trim", "ltrim", "rtrim", "substring", "left", "right",
     "reverse", "any", "all", "none", "single", "isempty", "elementid"}
)  # fmt: skip
# Of the forbidden words, those that change something. The others are reads outside the subset.
WRITES = frozenset(
    {"CREATE", "MERGE", "DELETE", "DETACH", "SET", "REMOVE", "LOAD", "CSV", "FOREACH", "FINISH",
     "TERMINATE", "GRANT", "DENY", "REVOKE", "DROP", "ALTER", "START", "STOP", "ENABLE", "RENAME",
     "INSERT", "COMMIT", "TRANSACTIONS", "PERIODIC", "IMPORT", "EXECUTE"}
)  # fmt: skip
CALLABLE_KEYWORDS = frozenset({"COUNT", "ANY"})
START = frozenset({"MATCH", "OPTIONAL", "UNWIND", "WITH"})
RESERVED = CLAUSES | EXPRESSION_WORDS | FORBIDDEN | {"ALL", "NONE", "SINGLE"}
QUANTIFIERS = frozenset({"any", "all", "none", "single"})
OPERATORS = frozenset({"=", "<>", "<", "<=", ">", ">=", "+", "-", "*", "/", "%"})

_TOKEN = re.compile(
    r"""
    (?P<space>\s+)
  | (?P<comment>//|/\*)
  | (?P<string>'(?:[^'\\]|\\.)*'|"(?:[^"\\]|\\.)*")
  | (?P<backtick>`)
  | (?P<param>\$[A-Za-z_][A-Za-z0-9_]*)
  | (?P<number>\d+(?:\.\d+)?(?:[eE][+-]?\d+)?)
  | (?P<name>[A-Za-z_][A-Za-z0-9_]*)
  | (?P<op><>|<=|>=|=~|\.\.|[-<>()\[\]{}:,.|*+/=;%])
    """,
    re.VERBOSE,
)


class Rejected(Exception):
    """The query broke a rule. The message names the rule, never the data."""


@dataclass(frozen=True, slots=True)
class Token:
    kind: str
    text: str
    start: int = field(default=0, compare=False)

    @property
    def word(self) -> str:
        return self.text.upper() if self.kind == "name" else ""

    @property
    def opens(self) -> bool:
        return self.kind == "op" and self.text in "([{"

    @property
    def closes(self) -> bool:
        return self.kind == "op" and self.text in ")]}"


def tokenise(cypher: str) -> list[Token]:
    tokens, at = [], 0
    while at < len(cypher):
        match = _TOKEN.match(cypher, at)
        if match is None:
            raise Rejected(f"unexpected character U+{ord(cypher[at]):04X}")
        kind = match.lastgroup or ""
        if kind == "comment":
            raise Rejected("comments are not allowed")
        if kind == "backtick":
            raise Rejected("quoted names are not allowed")
        # Neo4j replaces \\uXXXX before it parses, so a string could end early for it alone.
        if kind == "string" and "\\" in match.group():
            raise Rejected("backslashes are not allowed in strings")
        if kind != "space":
            tokens.append(Token(kind, match.group(), at))
        at = match.end()
    return tokens


def validate(cypher: str, row_cap: int = ROW_CAP) -> str:
    """The query to run, with its final LIMIT forced. Raises Rejected.

    The forced LIMIT is one more than `row_cap`, so that `run_generated` can tell a result that
    was cut off from one that has exactly `row_cap` rows. A smaller LIMIT stays as written.
    """
    if len(cypher) > MAX_CYPHER_CHARS:
        raise Rejected("the query is too long")
    tokens = tokenise(cypher)
    text = cypher
    if tokens and tokens[-1].text == ";":
        text = cypher[: tokens.pop().start]
    if any(t.text == ";" for t in tokens):
        raise Rejected("only one statement is allowed")
    if not tokens or tokens[0].word not in START:
        raise Rejected("the query must start with MATCH, OPTIONAL MATCH, UNWIND or WITH")
    if any(t.kind == "param" and t.text != "$run_id" for t in tokens):
        raise Rejected("the only parameter is $run_id")
    _check_brackets(tokens)
    number = _Parser(tokens).query()
    if number is None:
        return f"{text.rstrip()} LIMIT {row_cap + 1}"
    capped = min(int(number.text), row_cap + 1)
    return f"{text[: number.start]}{capped}{text[number.start + len(number.text) :]}".rstrip()


def _check_brackets(tokens: list[Token]) -> None:
    stack: list[str] = []
    for token in tokens:
        if token.opens:
            stack.append(token.text)
            if len(stack) > MAX_DEPTH:
                raise Rejected("the query is nested too deeply")
        elif token.closes and (not stack or stack.pop() != "([{"[")]}".index(token.text)]):
            raise Rejected("unbalanced brackets")
    if stack:
        raise Rejected("unbalanced brackets")


_END = Token("end", "")


@dataclass(frozen=True, slots=True)
class _Step:
    """A relationship as written: its types (none for any), "->", "<-" or "-", and for a
    variable-length one the least number of steps."""

    types: tuple[str, ...]
    direction: str
    least: int | None = None

    def text(self, start: str, end: str) -> str:
        inside = (f":{'|'.join(self.types)}" if self.types else "") + (
            "*.." if self.least is not None else ""
        )
        left = "<-" if self.direction == "<-" else "-"
        right = "->" if self.direction == "->" else "-"
        return f"({start}){left}{f'[{inside}]' if inside else ''}{right}({end})"


def _listed(types: tuple[str, ...]) -> str:
    return ", ".join(
        f"({a})-[:{name}]->({b})" for name in types for a, b in sorted(ENDPOINTS[name])
    )


class _Parser:
    """Recursive descent. Each method consumes what it knows or raises Rejected."""

    def __init__(self, tokens: list[Token]) -> None:
        self.tokens = tokens
        self.i = 0
        self.depth = 0
        self.bound: set[str] = set()  # variables that hold nodes introduced with a label
        self.labels: dict[str, str] = {}  # of the bound variables introduced with one label
        self.sizes: dict[str, int] = {}  # how many values a variable may hold, at most
        self.work = 0  # of this clause, so far

    # --- Tokens ---

    def peek(self, ahead: int = 0) -> Token:
        at = self.i + ahead
        return self.tokens[at] if at < len(self.tokens) else _END

    def take(self) -> Token:
        token = self.peek()
        self.i += 1
        return token

    def at(self, *texts: str) -> bool:
        return all(self.peek(k).kind == "op" and self.peek(k).text == t
                   for k, t in enumerate(texts))  # fmt: skip

    def word(self, *words: str) -> bool:
        return self.peek().word in words

    def expect(self, text: str, what: str) -> None:
        if not self.at(text):
            raise self.unexpected(what)
        self.i += 1

    def unexpected(self, what: str) -> Rejected:
        token = self.peek()
        if token.word in WRITES:
            return Rejected(f"{token.word} is not allowed: the query must only read")
        if token.word in FORBIDDEN:
            return Rejected(f"{token.word} is not allowed in a generated query")
        seen = token.word if token.word in RESERVED else token.kind
        if token.kind == "op":
            seen = repr(token.text)
        return Rejected(f"{seen} is not supported here: expected {what}")

    def name(self, what: str) -> str:
        """A new variable or alias. Keywords can't be one: Neo4j may read them differently."""
        token = self.peek()
        if token.kind != "name" or (token.word in RESERVED and token.word != "COUNT"):
            raise self.unexpected(what)
        self.i += 1
        return token.text

    def spend(self, values: int) -> None:
        self.work += values
        if self.work > MAX_WORK:
            raise Rejected("the query could build too large a value")

    def repeated(self, first: int, source: int) -> None:
        """What was spent since `first` happens once for each value of a list of `source`."""
        each = self.work - first
        self.work = first
        self.spend(each * max(1, source))

    # --- Clauses ---

    def query(self) -> Token | None:
        """The number of the final LIMIT, if there is one."""
        while self.peek() is not _END:
            self.work = 0
            token = self.take()
            if token.word == "OPTIONAL" and not self.word("MATCH"):
                raise Rejected("OPTIONAL must be followed by MATCH")
            if token.word == "OPTIONAL":
                token = self.take()
            if token.word == "MATCH":
                self.path(bind=True)
                while self.at(","):
                    self.i += 1
                    self.path(bind=True)
                self.where()
            elif token.word == "UNWIND":
                self.expression()
                self.sizes[self.alias()] = self.work
            elif token.word == "WITH":
                self.bound = self.projection()
                self.order()
                self.limit()
                self.where()
            elif token.word == "RETURN":
                self.projection()
                self.order()
                number = self.limit()
                if self.word(*CLAUSES):
                    raise Rejected("RETURN must be the last clause")
                if self.peek() is not _END:
                    raise self.unexpected("the end")
                return number
            else:
                self.i -= 1
                raise self.unexpected("a clause")
        raise Rejected("the query needs exactly one RETURN, at the end")

    def where(self) -> None:
        if self.word("WHERE"):
            self.i += 1
            self.expression()

    def alias(self) -> str:
        if not self.word("AS"):
            raise self.unexpected("AS")
        self.i += 1
        return self.name("an alias")

    def projection(self) -> set[str]:
        """The node variables that a WITH carries on. Everything else leaves the scope."""
        kept: set[str] = set()
        labels: dict[str, str] = {}
        sizes: dict[str, int] = {}
        if self.word("DISTINCT"):
            self.i += 1
        while True:
            if self.at("*"):
                self.i += 1
                kept |= self.bound
                labels |= self.labels
                sizes |= self.sizes
                self.spend(sum(self.sizes.values()))
            else:
                start, before = self.i, self.work
                self.expression()
                variable = self.tokens[start].text
                alone = self.i == start + 1 and variable in self.bound
                name = variable
                if self.word("AS"):
                    name = self.alias()
                labels.pop(name, None)
                if alone:
                    kept.add(name)
                    if variable in self.labels:
                        labels[name] = self.labels[variable]
                sizes[name] = self.work - before
            if not self.at(","):
                self.sizes = sizes
                self.labels = labels
                return kept
            self.i += 1

    def order(self) -> None:
        if not self.word("ORDER"):
            return
        self.i += 1
        if not self.word("BY"):
            raise Rejected("ORDER must be followed by BY")
        while True:
            self.i += 1
            self.expression()
            if self.word("ASC", "ASCENDING", "DESC", "DESCENDING"):
                self.i += 1
            if not self.at(","):
                return

    def limit(self) -> Token | None:
        if not self.word("LIMIT"):
            return None
        self.i += 1
        number = self.take()
        if number.kind != "number" or not number.text.isdigit():
            raise Rejected("LIMIT takes a whole number")
        return number

    # --- Patterns ---

    def path(self, bind: bool) -> None:
        """[name =] node (relationship node)*. In a MATCH its new nodes join the scope."""
        known = set(self.bound)
        if bind and self.peek().kind == "name":
            self.sizes[self.name("a node pattern")] = PATH_WORK
            self.expect("=", "a node pattern")
        variable, label = self.node()
        found = [variable]
        while self.relationship_starts():
            step = self.relationship()
            variable, end = self.node()
            found.append(variable)
            self.joins(label, step, end)
            label = end
        if self.at("+") or self.at("*") or self.at("{") or self.at("("):
            raise Rejected("quantified paths are not allowed")
        variables = {v for v in found if v is not None}
        if known and not variables & known:
            raise Rejected("a further path must share a node with the paths before it")

    def joins(self, start: str | None, step: _Step, end: str | None) -> None:
        """Refuses a step that can only find nothing in the graph. Only where that is certain:
        both labels known, and a single step or a path of FEEDS alone."""
        if "FEEDS" in step.types and step.direction == "-":
            raise Rejected("FEEDS needs a direction: (upstream)-[:FEEDS]->(downstream)")
        if start is None or end is None:
            return
        if step.least is not None and (step.types != ("FEEDS",) or step.least == 0):
            return  # several steps may pass through other labels; none is the node itself
        types = step.types or tuple(ENDPOINTS)
        pairs = {pair for name in types for pair in ENDPOINTS[name]}
        wanted = {
            "->": {(start, end)},
            "<-": {(end, start)},
            "-": {(start, end), (end, start)},
        }[step.direction]
        if pairs & wanted:
            return
        written = step.text(start, end)
        if not step.types:
            raise Rejected(f"{written} matches nothing: no relationship joins them that way")
        raise Rejected(f"{written} matches nothing: the graph only has {_listed(step.types)}")

    def node(self) -> tuple[str | None, str | None]:
        """The variable, if there is one, and the node's label, if it has exactly one known."""
        self.expect("(", "a node pattern")
        variable = None
        if self.peek().kind == "name":
            variable = self.name("a node variable")
        labels = self.names(LABELS, "label") if self.at(":") else []
        scoped = self.at("{") and self.properties()
        if self.word("WHERE"):
            raise Rejected("WHERE inside a node pattern is not allowed")
        self.expect(")", "the end of a node pattern")
        if not labels:
            if variable is None:
                raise Rejected("anonymous nodes are not allowed: give every node a label")
            if variable not in self.bound:
                raise Rejected(f"node {variable[:40]} needs a label where it first appears")
        run_label = next((label for label in labels if label in RUN_LABELS), None)
        if run_label is not None and not scoped:
            raise Rejected(
                f"a run node needs run_id: $run_id in its pattern, so write "
                f"({(variable or '')[:40]}:{run_label} {{run_id: $run_id}}) here; a WHERE "
                "condition on run_id is not enough"
            )
        label = labels[0] if len(labels) == 1 else None
        if variable is not None:
            if variable not in self.bound and label is not None:
                self.labels[variable] = label
            label = label or self.labels.get(variable)
            self.bound.add(variable)
            self.sizes[variable] = NODE_WORK
        return variable, label

    def names(self, known: frozenset[str], what: str) -> list[str]:
        """:A or :A|B"""
        found = []
        while True:
            self.i += 1  # ":" or "|"
            token = self.take()
            if token.kind != "name":
                raise Rejected(f"a {what} is missing")
            if token.text == MARKER_LABEL:
                raise Rejected(f"{MARKER_LABEL} is internal")
            if token.text not in known:
                raise Rejected(f"unknown {what} {token.text[:40]}")
            found.append(token.text)
            if not self.at("|"):
                return found

    def properties(self) -> bool:
        """{key: value, ...} with simple values. Whether it has `run_id: $run_id`."""
        keys: list[str] = []
        scoped = False
        while True:
            self.i += 1  # "{" or ","
            key = self.take()
            if key.kind != "name":
                raise Rejected("a property name is missing")
            self.expect(":", "a property value")
            value = self.take()
            if value.kind == "op" and value.text == "-":
                value = self.take()
                if value.kind != "number":
                    raise Rejected("a pattern takes only simple values")
            elif value.kind == "name" and value.word not in ("TRUE", "FALSE", "NULL"):
                self.i -= 1
                self.name("a simple value")
                if self.at("."):
                    self.i += 1
                    if self.take().kind != "name":
                        raise Rejected("a property name is missing")
            elif value.kind not in ("name", "string", "number", "param"):
                raise Rejected("a pattern takes only simple values")
            if key.text in keys:
                raise Rejected("a property appears twice in a pattern")
            keys.append(key.text)
            scoped |= key.text == "run_id" and value.kind == "param"
            if self.at("}"):
                self.i += 1
                return scoped
            if not self.at(","):
                raise Rejected("a pattern takes only simple values")

    def relationship_starts(self) -> bool:
        return (
            self.at("-", "[") or self.at("-", "-") or self.at("-", ">")
            or self.at("<", "-", "[") or self.at("<", "-", "-")
        )  # fmt: skip

    def relationship(self) -> _Step:
        left = self.at("<")
        if left:
            self.i += 1
        self.expect("-", "a relationship")
        types: list[str] = []
        least = None
        if self.at("["):
            self.i += 1
            variable = None
            if self.peek().kind == "name":
                variable = self.name("a relationship variable")
                self.sizes[variable] = NODE_WORK
            types = self.names(TOPOLOGY_TYPES | RUN_TYPES, "relationship type") \
                if self.at(":") else []  # fmt: skip
            if self.at("*"):
                least = self.hops(types)
                if variable is not None:
                    self.sizes[variable] = PATH_WORK
            if self.at("{"):
                self.properties()
            self.expect("]", "the end of a relationship")
        self.expect("-", "a relationship")
        right = self.at(">")
        if right:
            self.i += 1
        direction = "->" if right and not left else "<-" if left and not right else "-"
        return _Step(tuple(types), direction, least)

    def hops(self, types: list[str]) -> int:
        """*N..M or *..M with M at most MAX_HOPS, or *N for exactly N. The least number."""
        if not types or any(name not in TOPOLOGY_TYPES for name in types):
            raise Rejected("variable-length paths only along topology relationships")
        self.i += 1
        bound = f"variable-length paths need an upper bound of at most {MAX_HOPS}"
        lower = self.peek()
        if lower.kind == "number":
            if not lower.text.isdigit():
                raise Rejected(bound)
            self.i += 1
            if not self.at(".."):  # exactly N steps
                if int(lower.text) > MAX_HOPS:
                    raise Rejected(bound)
                return int(lower.text)
        dots, upper = self.at(".."), self.peek(1)
        whole = upper.kind == "number" and upper.text.isdigit()
        if not dots or not whole or int(upper.text) > MAX_HOPS:
            raise Rejected(bound)
        self.i += 2
        return min(int(lower.text), MAX_HOPS + 1) if lower.kind == "number" else 1

    # --- Expressions ---

    def expression(self) -> bool:
        """Operands joined by operators. Precedence doesn't matter here. True for a bare path."""
        self.depth += 1
        if self.depth > 4 * MAX_DEPTH:
            raise Rejected("the query is nested too deeply")
        is_path, count = self.operand(), 1
        while self.operator():
            if is_path and self.tokens[self.i - 1].text in ("+", "*"):
                raise Rejected("quantified paths are not allowed")
            is_path = self.operand()
            count += 1
        self.depth -= 1
        return is_path and count == 1

    def operator(self) -> bool:
        token = self.peek()
        if token.kind == "op" and token.text in OPERATORS:
            self.i += 1
            return True
        if token.word in ("AND", "OR", "XOR", "IN", "CONTAINS"):
            self.i += 1
            return True
        if token.word in ("STARTS", "ENDS"):
            self.i += 1
            if not self.word("WITH"):
                raise self.unexpected("WITH")
            self.i += 1
            return True
        return False

    def operand(self) -> bool:
        while self.word("NOT") or self.at("-") or self.at("+"):
            self.i += 1
        is_path = self.primary()
        while True:
            if self.at("."):
                self.i += 1
                if self.take().kind != "name":
                    raise Rejected("a property name is missing")
                if self.at("("):
                    raise Rejected("functions with a namespace are not allowed")
            elif self.at("["):
                self.i += 1
                if not self.at(".."):
                    self.expression()
                if self.at(".."):
                    self.i += 1
                    if not self.at("]"):
                        self.expression()
                self.expect("]", "the end of an index")
            elif self.word("IS"):
                self.i += 1
                if self.word("NOT"):
                    self.i += 1
                if not self.word("NULL"):
                    raise self.unexpected("NULL")
                self.i += 1
            elif self.at(":"):
                raise Rejected("label tests are only allowed in patterns")
            elif self.at("{") or (is_path and self.at("(")):
                raise Rejected("subqueries, map projections and quantified paths are not allowed")
            else:
                return is_path
            is_path = False

    def primary(self) -> bool:
        token = self.peek()
        if token.kind in ("number", "string", "param") or token.word in ("TRUE", "FALSE", "NULL"):
            self.i += 1
            self.spend(1 + len(token.text) // CHARS_PER_VALUE)
        elif self.at("("):
            return self.group()
        elif self.at("["):
            self.brackets()
        elif self.at("{"):
            self.map()
        elif token.word == "CASE":
            self.case()
        elif token.kind == "name" and self.peek(1) == Token("op", "("):
            self.call()
        else:
            name = self.name("a value")
            stored = name in self.bound and self.at(".")  # one property of a node
            self.spend(PROPERTY_WORK if stored else self.sizes.get(name, 1))
        return False

    def group(self) -> bool:
        """A path pattern if a relationship follows the brackets, else an expression."""
        start, depth = self.i, 0
        for end in range(start, len(self.tokens)):
            depth += self.tokens[end].opens - self.tokens[end].closes
            if depth == 0:
                break
        self.i = end + 1
        is_path = self.relationship_starts()
        self.i = start
        if is_path:
            outer, labels, sizes = set(self.bound), dict(self.labels), dict(self.sizes)
            self.path(bind=False)
            self.bound, self.labels, self.sizes = outer, labels, sizes
            self.spend(PATH_WORK)
            return True
        self.i += 1
        is_path = self.expression()
        self.expect(")", "the end of the brackets")
        return is_path

    def brackets(self) -> None:
        """A list or a list comprehension."""
        self.i += 1
        if self.at("]"):
            self.i += 1
            return
        if self.peek().kind == "name" and self.peek(1).word == "IN":
            self.over_list(mapped=True)
        else:
            while True:
                if (self.expression() and self.word("WHERE")) or self.at("|"):
                    raise Rejected("pattern comprehensions are not allowed: return one row each")
                if not self.at(","):
                    break
                self.i += 1
        self.expect("]", "the end of a list")

    def over_list(self, mapped: bool) -> None:
        """x IN list [WHERE condition] [| value]"""
        outer, labels, sizes = set(self.bound), dict(self.labels), dict(self.sizes)
        variable, before = self.name("a variable"), self.work
        if not self.word("IN"):
            raise self.unexpected("IN")
        self.i += 1
        self.expression()
        first = self.work
        source = first - before
        self.bound.discard(variable)
        self.labels.pop(variable, None)
        self.sizes[variable] = source
        self.where()
        if mapped and self.at("|"):
            self.i += 1
            self.expression()
        self.repeated(first, source)
        self.bound, self.labels, self.sizes = outer, labels, sizes

    def map(self) -> None:
        while True:
            self.i += 1  # "{" or ","
            if self.take().kind != "name":
                raise Rejected("a property name is missing")
            self.expect(":", "a value")
            self.expression()
            if not self.at(","):
                self.expect("}", "the end of a map")
                return

    def case(self) -> None:
        self.i += 1
        if not self.word("WHEN"):
            self.expression()
        if not self.word("WHEN"):
            raise self.unexpected("WHEN")
        while self.word("WHEN"):
            self.i += 1
            self.expression()
            if not self.word("THEN"):
                raise self.unexpected("THEN")
            self.i += 1
            self.expression()
        if self.word("ELSE"):
            self.i += 1
            self.expression()
        if not self.word("END"):
            raise self.unexpected("END")
        self.i += 1

    def call(self) -> None:
        token = self.peek()
        function = token.text.lower()
        if function == "collect":
            raise Rejected("collect is not allowed: return one row for each item")
        if token.word in FORBIDDEN - CALLABLE_KEYWORDS:
            raise self.unexpected("a value")
        if function not in FUNCTIONS:
            raise Rejected(f"function {token.text[:40]} is not allowed")
        self.i += 2
        if function in QUANTIFIERS:
            self.over_list(mapped=False)
        elif self.at("*") and function == "count":
            self.i += 1
        elif not self.at(")"):
            if self.word("DISTINCT"):
                self.i += 1
            self.expression()
            while self.at(","):
                self.i += 1
                self.expression()
        self.expect(")", "the end of the arguments")


# --- Running ----------------------------------------------------------------------------------


async def run_generated(
    driver: AsyncDriver, query: str, run_id: str, row_cap: int = ROW_CAP
) -> tuple[list[dict[str, Any]], int]:
    """The rows, at most `row_cap`, and how many there were up to row_cap + 1.

    Raises Rejected if EXPLAIN finds the query isn't read-only, or if it needs too much time or
    memory, and GraphUnavailable if the graph can't be asked.
    """
    statement: LiteralString = query  # checked above: mypy treats LiteralString as str
    parameters = {"run_id": run_id}
    try:
        async with (
            asyncio.timeout(CLIENT_TIMEOUT_S),
            driver.session(database=DATABASE, default_access_mode=READ_ACCESS) as session,
        ):
            transaction = await session.begin_transaction(timeout=QUERY_TIMEOUT_S)
            try:
                summary = await (
                    await transaction.run("EXPLAIN " + statement, parameters)
                ).consume()
                if summary.query_type != "r":
                    raise Rejected(
                        f"EXPLAIN reports query type {summary.query_type!r}, not read-only 'r'"
                    )
                result = await transaction.run(statement, parameters)
                keys, rows, seen = result.keys(), [], 0
                async for record in result:
                    seen += 1
                    if seen > row_cap:
                        break
                    rows.append({key: jsonable(record[key]) for key in keys})
                return rows, seen
            finally:
                if not transaction.closed():
                    with contextlib.suppress(Neo4jError, DriverError, OSError):
                        await transaction.rollback()  # it only read; nothing it did may stay
    except TimeoutError as error:
        raise Rejected(f"it took longer than {CLIENT_TIMEOUT_S:g} s") from error
    except Neo4jError as error:
        code = error.code or ""
        if "TransactionTimedOut" in code or "OutOfMemory" in code:
            raise Rejected("it needs too much time or memory") from error
        if code.startswith("Neo.ClientError.Statement") or code.startswith(
            "Neo.ClientError.Security"
        ):
            raise Rejected(f"Neo4j refused the query: {code}") from error
        raise GraphUnavailable(f"{type(error).__name__}: {code}") from error
    except (DriverError, OSError) as error:
        raise GraphUnavailable(f"{type(error).__name__}: {error}") from error


def jsonable(value: Any) -> Any:
    """Nodes, relationships and paths as plain data; anything unusual as text."""
    if isinstance(value, str) and len(value) > MAX_TEXT:
        return value[:MAX_TEXT] + "…"
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    if isinstance(value, (list, tuple)):
        more = [f"… {len(value) - MAX_LIST} more"] if len(value) > MAX_LIST else []
        return [jsonable(v) for v in value[:MAX_LIST]] + more
    if isinstance(value, dict):
        return {str(k): jsonable(v) for k, v in value.items()}
    if hasattr(value, "labels"):
        return {"labels": sorted(value.labels), "properties": jsonable(dict(value))}
    if hasattr(value, "type") and hasattr(value, "start_node"):
        return {"type": value.type, "properties": jsonable(dict(value))}
    if hasattr(value, "nodes") and hasattr(value, "relationships"):
        return {"nodes": [jsonable(n) for n in value.nodes]}
    return str(value)
