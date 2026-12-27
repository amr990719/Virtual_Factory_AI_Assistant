"""Checks a generated Cypher query before anything runs it. `validate` rejects, never repairs.

It parses a small grammar, and what the grammar doesn't know is rejected. The rules, in
docs/adr/0018-generated-cypher.md:

- One statement, no comments, no backticks, no backslashes, no parameters except `$run_id`.
- Clauses: MATCH, OPTIONAL MATCH, WHERE, WITH, RETURN, ORDER BY, LIMIT, UNWIND. Nothing that
  writes, calls procedures, loads files, administers or opens a subquery. UNION joins complete
  queries: each part is checked on its own, with nothing in scope from the one before.
- Only known labels and relationship types. A node is introduced with a label, so that the next
  rule can be checked: every node with a run label carries `run_id: $run_id` in its pattern.
- Patterns are plain nodes and relationships: no inline WHERE, no quantifiers, no path selectors,
  and only simple values in their property maps. Paths in one scope are joined: a further path
  shares a node with the others, equals one of their properties, or names one entity by its ID.
  At most one path of a scope may be none of these.
- Functions from a short list, none with a namespace. Variable-length paths only along topology
  relationships, with an upper bound.
- A step between two nodes of known labels must be one that the graph has (`ENDPOINTS`), in the
  written direction: a query that can only find nothing is refused and the model told why.
  FEEDS needs a direction, because upstream and downstream are both machines.
- The final LIMIT, of each part of a UNION, is forced down to one more than the row cap, or
  added, so that a cut-off shows.
- Bounded work: nothing gathers rows into a list or matches a regular expression, and no clause
  may handle more than `MAX_WORK` values per row. So a row stays small whatever the graph holds.

`repair` comes before that, for slips with a single possible meaning, such as a relationship
written against the only direction it has. It returns text that `validate` still has to accept, so
it can't let anything through.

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
from factory.graph.schema import MARKER_LABEL, NODE_PROPERTIES, RUN_LABELS, TOPOLOGY_LABELS

ROW_CAP = 50
MAX_HOPS = 10
MAX_CYPHER_CHARS = 2000
MAX_DEPTH = 25
MAX_LIST, MAX_TEXT = 100, 500  # what one returned value may hold
MAX_REASON = 300  # of a message from Neo4j's compiler
# Values that a clause may handle for one row, counted from above. Neo4j can't interrupt a single
# expression, and the driver decodes a row on the event loop that the simulation runs on.
MAX_WORK = 2000
PROPERTY_WORK, NODE_WORK, PATH_WORK = 2, 20, 400  # a path has several nodes and relationships
CHARS_PER_VALUE = 10
CLIENT_TIMEOUT_S = 2 * QUERY_TIMEOUT_S
# Properties that hold the ID of an entity, never that of the run.
ENTITY_KEYS = frozenset(
    {"id", "asset_id", "alert_id", "command_id", "work_order_id", "sensor_id", "event_id",
     "engineer_id", "buffer_id", "part_id"}
)  # fmt: skip
PIN_KEYS = ENTITY_KEYS | {"name"}  # equal to a value, they leave one entity and its records

TOPOLOGY_TYPES = frozenset(
    {"LOCATED_IN", "PART_OF", "HAS_COMPONENT", "CAN_FAIL_WITH", "MONITORS", "RESPONSIBLE_FOR",
     "FEEDS"}
)  # fmt: skip
RUN_TYPES = frozenset(
    {"STATE_OF", "IN_RUN", "AFFECTS", "RAISED_BY", "SUSPECTED_CAUSE", "TARGETS", "TRIGGERED_BY",
     "FOR_MACHINE", "ASSIGNED_TO", "ADDRESSES", "CONFIRMED_CAUSE", "REPAIRS", "MEASURED_FOR",
     "READING_OF", "OCCURRED_ON", "ABOUT_ALERT", "ABOUT_ACTION", "ABOUT_ORDER",
     "INVOLVES_ENGINEER", "HELD_BY"}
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
    "STATE_OF": frozenset(
        {
            ("MachineState", "Machine"),
            ("MachineStateHistory", "Machine"),
            ("EngineerState", "Engineer"),
        }
    ),
    "IN_RUN": frozenset(
        (label, "SimulationRun") for label in RUN_LABELS if label != "SimulationRun"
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
    "MEASURED_FOR": frozenset({("MachineMetrics", "Machine")}),
    "READING_OF": frozenset({("SensorReading", "Sensor")}),
    "OCCURRED_ON": frozenset({("Event", "Machine")}),
    "ABOUT_ALERT": frozenset({("Event", "Alert")}),
    "ABOUT_ACTION": frozenset({("Event", "ControlAction")}),
    "ABOUT_ORDER": frozenset({("Event", "WorkOrder")}),
    "INVOLVES_ENGINEER": frozenset({("Event", "Engineer")}),
    "HELD_BY": frozenset({("Workpiece", "Machine"), ("Workpiece", "BufferState")}),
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
YES_OR_NO = (
    "For a yes/no question use one query without UNION that counts: "
    "MATCH ... RETURN count(x) > 0 AS found"
)
RESERVED = CLAUSES | EXPRESSION_WORDS | FORBIDDEN | {"ALL", "NONE", "SINGLE"}
# What to write instead of a construct outside the subset.
INSTEAD = {
    "EXISTS": "write the path itself as the condition, as in WHERE (m)-[:FEEDS]->(:Machine) or "
    "WHERE NOT (m)-[:FEEDS]->(:Machine), or count the matches: RETURN count(x) > 0 AS found",
    "MATCH": "a MATCH can't be nested in an expression: put it before, as a clause of its own, "
    "and compare with its variables",
    "SKIP": "use ORDER BY and LIMIT",
}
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
    def end(self) -> int:
        return self.start + len(self.text)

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
    Each part of a UNION has a LIMIT of its own.
    """
    text, tokens = _statement(cypher)
    edits = []
    for number, end in _Parser(tokens).query():
        if number is None:
            edits.append(_Edit(end, end, f" LIMIT {row_cap + 1}"))
        else:
            capped = min(int(number.text), row_cap + 1)
            edits.append(_Edit(number.start, number.end, str(capped)))
    return _edited(text, edits)


def repair(cypher: str) -> tuple[str, list[str]]:
    """The query with its unambiguous slips corrected, and what was corrected.

    Only where one reading is possible: a relationship written against the only direction that
    it has between these labels, a run node without its run, shared topology with one, and
    `a.b NOT IN list`. Raises Rejected, with the reason, for what is wrong beyond these. The
    result is not checked: it goes through `validate` like any other query.
    """
    text, tokens = _statement(cypher)
    parser = _Parser(tokens, repairing=True)
    parser.query()
    return _edited(text, parser.edits), parser.repairs


def _statement(cypher: str) -> tuple[str, list[Token]]:
    """The text without a final semicolon, and its tokens, if they can be one statement."""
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
    return text.rstrip(), tokens


@dataclass(frozen=True, slots=True, order=True)
class _Edit:
    start: int
    end: int
    text: str


def _edited(text: str, edits: list[_Edit]) -> str:
    for edit in sorted(edits, reverse=True):
        text = text[: edit.start] + edit.text + text[edit.end :]
    return text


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
    first: int = 0  # the places of its first and last token
    last: int = 0

    def text(self, start: str, end: str) -> str:
        inside = (f":{'|'.join(self.types)}" if self.types else "") + (
            "*.." if self.least is not None else ""
        )
        left = "<-" if self.direction == "<-" else "-"
        right = "->" if self.direction == "->" else "-"
        return f"({start}){left}{f'[{inside}]' if inside else ''}{right}({end})"


_Value = tuple[str, str] | None  # a variable and its property ("" for itself), or a literal


def _equalities(condition: list[Token]) -> list[tuple[_Value, _Value]]:
    """What a condition surely demands to be equal: its `a.b = c.d`, `a.b = c`, `a.b = 'x'` and
    `a.b IN ['x', 'y']` that are joined by AND alone. Nothing when it is not that plain."""
    parts: list[list[Token]] = [[]]
    depth = 0
    for token in condition:
        depth += token.opens - token.closes
        if depth == 0 and token.word in ("OR", "XOR", "CASE"):
            return []
        if depth == 0 and token.word == "AND":
            parts.append([])
        else:
            parts[-1].append(token)

    def value(tokens: list[Token]) -> _Value:
        """Raises ValueError for anything else."""
        kinds = [t.kind for t in tokens]
        if kinds == ["string"] or kinds == ["number"]:
            return None
        if kinds == ["name"] and tokens[0].word not in RESERVED:
            return tokens[0].text, ""
        if kinds == ["name", "op", "name"] and tokens[1].text == ".":
            return tokens[0].text, tokens[2].text
        raise ValueError

    found = []
    for part in parts:
        texts = [t.word or t.text for t in part]
        with contextlib.suppress(ValueError):
            if "=" in texts:
                at = texts.index("=")
                found.append((value(part[:at]), value(part[at + 1 :])))
            elif (
                texts[3:5] == ["IN", "["]
                and texts[-1] == "]"
                and all(t.kind == "string" or t.text == "," for t in part[5:-1])
            ):
                found.append((value(part[:3]), None))
    return found


def _listed(types: tuple[str, ...]) -> str:
    return ", ".join(
        f"({a})-[:{name}]->({b})" for name in types for a, b in sorted(ENDPOINTS[name])
    )


def _between(start: str, end: str) -> str:
    """How the graph joins two labels, directly or through one other: for a refusal."""
    direct, through = [], []
    for name, pairs in sorted(ENDPOINTS.items()):
        for a, b in sorted(pairs):
            if {a, b} == {start, end}:
                direct.append(f"({a})-[:{name}]->({b})")
            if name == "IN_RUN" or start not in (a, b):
                continue
            middle = b if a == start else a
            left = f"({start})-[:{name}]->" if a == start else f"({start})<-[:{name}]-"
            for other, ends in sorted(ENDPOINTS.items()):
                if other != "IN_RUN" and middle not in (start, end):
                    if (middle, end) in ends:
                        through.append(f"{left}({middle})-[:{other}]->({end})")
                    if (end, middle) in ends:
                        through.append(f"{left}({middle})<-[:{other}]-({end})")
    return " or ".join((direct or through)[:3])


@dataclass(slots=True)
class _Path:
    """A path of a MATCH: what may join it to the others."""

    nodes: set[str]
    tied: set[str]  # variables whose property or value one of its properties equals
    pinned: bool  # names one entity by its ID, or is the run


class _Parser:
    """Recursive descent. Each method consumes what it knows or raises Rejected.

    With `repairing`, it notes edits for the slips that `repair` corrects and goes on."""

    def __init__(self, tokens: list[Token], repairing: bool = False) -> None:
        self.tokens = tokens
        self.repairing = repairing
        self.edits: list[_Edit] = []
        self.repairs: list[str] = []
        self.i = 0
        self.depth = 0
        self.bound: set[str] = set()  # variables that hold nodes introduced with a label
        self.labels: dict[str, str] = {}  # of the bound variables introduced with one label
        self.sizes: dict[str, int] = {}  # how many values a variable may hold, at most
        self.work = 0  # of this clause, so far
        self.tied: set[str] = set()  # of the path being read, as in _Path
        self.pinned = False
        self.free = False  # whether the scope has its one path that nothing joins or pins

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
        if token.word == "GROUP" and self.peek(1).word == "BY":
            return Rejected("Cypher groups implicitly by RETURN or WITH keys; remove GROUP BY")
        if token.word == "HAVING":
            return Rejected("Cypher uses WITH and WHERE for aggregate filters; remove HAVING")
        if token.word in WRITES:
            return Rejected(f"{token.word} is not allowed: the query must only read")
        if token.word in FORBIDDEN:
            instead = f": {INSTEAD[token.word]}" if token.word in INSTEAD else ""
            return Rejected(f"{token.word} is not allowed in a generated query{instead}")
        seen = token.word if token.word in RESERVED else token.kind
        if token.kind == "op":
            seen = repr(token.text)
        return Rejected(f"{seen} is not supported here: expected {what}")

    def name(self, what: str) -> str:
        """A new variable or alias. Keywords can't be one: Neo4j may read them differently."""
        token = self.peek()
        if token.kind != "name" or (token.word in RESERVED and token.word != "COUNT"):
            subquery = token.word == "EXISTS" and self.peek(1).text == "{"
            if (
                token.word in RESERVED
                and self.peek(1).text in (":", ")", ",", "{", "=", "")
                and not subquery
            ):
                raise Rejected(
                    f"{token.word} is a keyword and can't be a name: expected {what}, so use "
                    f"another one, such as {token.text.lower()}_value"
                )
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

    def query(self) -> list[tuple[Token | None, int]]:
        """For each part of a UNION, or the only one: the number of its final LIMIT, if there is
        one, and where the part ends in the text."""
        parts = []
        kinds: set[bool] = set()
        reads: list[bool] = []
        first: list[str] | None = None
        while True:
            begin = self.i
            columns, number = self.part()
            parts.append((number, self.tokens[self.i - 1].end))
            reads.append(any(token.word == "MATCH" for token in self.tokens[begin : self.i]))
            if len(reads) > 1 and not all(reads):
                # Its row would come back whatever the other parts find: "true" and also "false".
                raise Rejected(f"each part of a UNION needs a MATCH. {YES_OR_NO}")
            if first is not None and columns != first:
                raise Rejected(
                    "the parts of a UNION must return the same column names in the same order: "
                    f"{', '.join(first)[:200]}"
                )
            first = columns
            if not self.word("UNION"):
                if self.word(*CLAUSES):
                    raise Rejected(
                        "RETURN must be the last clause: pass values on with WITH, and use one "
                        "RETURN at the end with one row for each item"
                    )
                if self.peek() is not _END:
                    raise self.unexpected("the end")
                return parts
            self.i += 1
            kinds.add(self.word("ALL"))
            self.i += self.word("ALL")
            if len(kinds) > 1:
                raise Rejected("UNION and UNION ALL can't be mixed")
            if self.peek().word not in START:
                raise self.unexpected(f"a query after UNION, starting with MATCH. {YES_OR_NO}")
            self.bound, self.labels, self.sizes, self.free = set(), {}, {}, False

    def part(self) -> tuple[list[str], Token | None]:
        """Clauses up to a RETURN: its column names, and the number of its LIMIT."""
        while self.peek() is not _END:
            self.work = 0
            token = self.take()
            if token.word == "OPTIONAL" and not self.word("MATCH"):
                raise Rejected("OPTIONAL must be followed by MATCH")
            if token.word == "OPTIONAL":
                token = self.take()
            if token.word == "MATCH":
                before, scalars = set(self.bound), set(self.sizes) - self.bound
                paths = [self.path(bind=True)]
                while self.at(","):
                    self.i += 1
                    paths.append(self.path(bind=True))
                self.join(before, scalars, paths, self.where())
            elif token.word == "UNWIND":
                self.expression()
                self.sizes[self.alias()] = self.work
            elif token.word == "WITH":
                self.bound, _ = self.projection()
                self.free &= bool(self.bound)
                self.order()
                self.limit()
                self.where()
            elif token.word == "RETURN":
                _, columns = self.projection()
                self.order()
                return columns, self.limit()
            else:
                self.i -= 1
                raise self.unexpected("a clause")
        raise Rejected("the query needs exactly one RETURN, at the end")

    def where(self) -> list[Token]:
        """The condition's tokens, if there is one."""
        start = self.i
        if self.word("WHERE"):
            self.i += 1
            self.expression()
        return self.tokens[start + 1 : self.i]

    def join(
        self, before: set[str], scalars: set[str], paths: list[_Path], condition: list[Token]
    ) -> None:
        """Refuses a path that multiplies the rows of the others, all with all.

        Work is bounded elsewhere (a timeout, a memory limit, the row cap), but such a query
        mostly answers another question than the one that was asked."""
        equal = _equalities(condition)
        joined = set(before)
        waiting = list(paths)
        while waiting:
            for path in waiting:
                tied, pinned = set(path.tied), path.pinned
                for left, right in equal:
                    for mine, other in ((left, right), (right, left)):
                        if mine is None or mine[0] not in path.nodes:
                            continue
                        if other is None:
                            pinned |= mine[1] in PIN_KEYS
                        else:
                            tied.add(other[0])
                if path.nodes & joined or tied & (joined | scalars) or pinned:
                    break
            else:
                path = waiting[0]
                if self.free:
                    raise Rejected(
                        "a further path must share a node with the paths before it or be tied to "
                        f"them by an ID{self.tie(joined, path)}"
                    )
                self.free = True
            waiting.remove(path)
            joined |= path.nodes

    def tie(self, joined: set[str], path: _Path) -> str:
        """How this path could be tied to the ones before it, as an example."""

        def machine(names: set[str]) -> tuple[str, str] | None:
            for name in sorted(names):
                label = self.labels.get(name)
                if label == "Machine":
                    return name, "id"
                if label is not None and "asset_id" in NODE_PROPERTIES[label]:
                    return name, "asset_id"
            return None

        ours, theirs = machine(path.nodes), machine(joined)
        if ours is None or theirs is None:
            return ""
        (name, key), (other, other_key) = ours, theirs
        return f", such as WHERE {name[:40]}.{key} = {other[:40]}.{other_key}"

    def alias(self) -> str:
        if not self.word("AS"):
            raise self.unexpected("AS")
        self.i += 1
        return self.name("an alias")

    def projection(self) -> tuple[set[str], list[str]]:
        """The node variables that a WITH carries on, and the names of all columns. Everything
        else leaves the scope."""
        kept: set[str] = set()
        columns: list[str] = []
        labels: dict[str, str] = {}
        sizes: dict[str, int] = {}
        if self.word("DISTINCT"):
            self.i += 1
        while True:
            if self.at("*"):
                self.i += 1
                columns.append("*")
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
                columns.append("".join(token.text for token in self.tokens[start : self.i]))
                if self.word("AS"):
                    name = columns[-1] = self.alias()
                labels.pop(name, None)
                if alone:
                    kept.add(name)
                    if variable in self.labels:
                        labels[name] = self.labels[variable]
                sizes[name] = self.work - before
            if not self.at(","):
                self.sizes = sizes
                self.labels = labels
                return kept, columns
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

    def path(self, bind: bool) -> _Path:
        """[name =] node (relationship node)*. In a MATCH its new nodes join the scope."""
        known = set(self.bound)
        self.tied, self.pinned = set(), False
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
        if not bind:
            # In a list, a path is a comprehension: refused there, and with a better reason.
            new = sorted(variables - known) if not self.at("|") and not self.word("WHERE") else []
            if new:
                raise Rejected(
                    f"a path in a condition can't introduce the variable {new[0][:40]}: put it "
                    "in a MATCH before, or leave the variable out"
                )
            if known and not variables & known:
                raise Rejected("a path in a condition must share a node with the MATCH before it")
        return _Path(variables, self.tied - variables, self.pinned)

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
        if self.repairing and {(b, a) for a, b in wanted} & pairs:
            self.reverse(step)
            self.repairs.append(f"reversed {written}")
            return
        between = _between(start, end)
        if not step.types:
            raise Rejected(
                f"{written} matches nothing: no relationship joins them that way"
                + (f", only {between}" if between else "")
            )
        reason = f"{written} matches nothing: the graph only has {_listed(step.types)}"
        if between and not any(f"[:{name}]" in between for name in step.types):
            reason += f"; {start} and {end} are joined by {between}"
        raise Rejected(reason)

    def reverse(self, step: _Step) -> None:
        first, last = self.tokens[step.first], self.tokens[step.last]
        if step.direction == "->":
            self.edits += [_Edit(first.start, first.start, "<"), _Edit(last.start, last.end, "")]
        else:
            self.edits += [_Edit(first.start, first.end, ""), _Edit(last.end, last.end, ">")]

    def node(self) -> tuple[str | None, str | None]:
        """The variable, if there is one, and the node's label, if it has exactly one known."""
        self.expect("(", "a node pattern")
        variable = None
        if self.peek().kind == "name":
            variable = self.name("a node variable")
            if self.at("-") and self.peek(1).kind in ("number", "name"):
                raise Rejected(
                    "a variable name can't contain '-': use a simple name, and put an ID such as "
                    "CNC-01 in the braces as {id: 'CNC-01'}"
                )
        labels = self.names(LABELS, "label") if self.at(":") else []
        previous = self.labels.get(variable) if variable is not None else None
        if variable is not None and previous is not None and labels and previous not in labels:
            raise Rejected(
                f"variable {variable[:40]} already names a node with label {previous}; "
                f"use a different variable for {' or '.join(labels)}"
            )
        known_label = previous or (labels[0] if len(labels) == 1 else None)
        braces = self.peek()
        keys: list[str] = []
        scoped = self.at("{") and self.properties(known_label, keys)
        if self.word("WHERE"):
            raise Rejected("WHERE inside a node pattern is not allowed")
        close = self.peek()
        self.expect(")", "the end of a node pattern")
        if not labels:
            if variable is None:
                raise Rejected(
                    "anonymous nodes are not allowed: give every node a label, such as (:Machine)"
                )
            if variable not in self.bound:
                raise Rejected(f"node {variable[:40]} needs a label where it first appears")
        run_label = next((label for label in labels if label in RUN_LABELS), None)
        if run_label == "SimulationRun" and len(labels) == 1:
            self.pinned = True  # there is one
        fixable = "run_id" not in keys and all(label in RUN_LABELS for label in labels)
        if run_label is not None and not scoped and self.repairing and fixable:
            scope = "run_id: $run_id"
            self.edits.append(
                _Edit(braces.end, braces.end, f"{scope}, ")
                if keys
                else _Edit(close.start, close.start, f" {{{scope}}}")
            )
            self.repairs.append(f"limited {run_label} to this run")
        elif run_label is not None and not scoped:
            raise Rejected(
                f"a run node needs run_id: $run_id in its pattern, so write "
                f"({(variable or '')[:40]}:{run_label} {{run_id: $run_id}}) here; a WHERE "
                "condition on run_id is not enough"
            )
        if variable is not None:
            if known_label is not None:
                self.labels[variable] = known_label
            self.bound.add(variable)
            self.sizes[variable] = NODE_WORK
        return variable, known_label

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

    def known_property(self, label: str | None, key: str) -> None:
        """Reject properties that cannot exist on a node of a known label."""
        if label is None or key in NODE_PROPERTIES[label]:
            return
        if label in RUN_LABELS and key == "version":
            return
        if label in TOPOLOGY_LABELS and key == "run_id":
            raise Rejected(f"{label} is shared topology and has no run_id; remove that filter")
        allowed = ", ".join(sorted(NODE_PROPERTIES[label]))
        having = sorted(x for x in NODE_PROPERTIES if key in NODE_PROPERTIES[x])
        elsewhere = (
            f". {key} is a property of {' and '.join(having)}" if 0 < len(having) < 4 else ""
        )
        raise Rejected(
            f"{label} has no property {key[:40]!r}; its properties are {allowed}{elsewhere}"
        )

    def properties(self, label: str | None = None, keys: list[str] | None = None) -> bool:
        """{key: value, ...} with simple values. Whether it has `run_id: $run_id`. Its keys are
        added to `keys`."""
        keys = [] if keys is None else keys
        first = self.i
        kept: list[str] = []  # what stays of the pairs when the run is taken out of topology
        scoped = False
        while True:
            self.i += 1  # "{" or ","
            key = self.take()
            if key.kind != "name":
                raise Rejected("a property name is missing")
            shared = (
                self.repairing
                and label in TOPOLOGY_LABELS
                and key.text == "run_id"
                and self.at(":")
                and self.peek(1).kind == "param"
            )
            if not shared:
                self.known_property(label, key.text)
            pair = self.i - 1
            self.expect(":", "a property value")
            value = self.take()
            if value.kind == "op" and value.text == "-":
                value = self.take()
                if value.kind != "number":
                    raise Rejected("a pattern takes only simple values")
            elif value.kind == "name" and value.word not in ("TRUE", "FALSE", "NULL"):
                self.i -= 1
                variable = self.name("a simple value")
                if self.at("."):
                    self.i += 1
                    prop = self.take()
                    if prop.kind != "name":
                        raise Rejected("a property name is missing")
                    self.known_property(self.labels.get(variable), prop.text)
                self.tied.add(variable)
            elif value.kind not in ("name", "string", "number", "param"):
                raise Rejected("a pattern takes only simple values")
            if value.kind == "param" and key.text in ENTITY_KEYS:
                raise Rejected(
                    f"$run_id identifies the simulation run, not {key.text}; "
                    "use the requested entity's identifier"
                )
            if key.text in keys:
                raise Rejected("a property appears twice in a pattern")
            keys.append(key.text)
            self.pinned |= key.text in PIN_KEYS and value.kind == "string"
            scoped |= key.text == "run_id" and value.kind == "param"
            if not shared:
                kept.append(" ".join(t.text for t in self.tokens[pair : self.i]))
            if self.at("}"):
                if len(kept) < len(keys):
                    rest = f"{{{', '.join(kept)}}}" if kept else ""
                    braces = _Edit(self.tokens[first].start, self.peek().end, rest)
                    self.edits.append(braces)
                    self.repairs.append(f"took run_id out of {label}, which every run shares")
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
        first, left = self.i, self.at("<")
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
        return _Step(tuple(types), direction, least, first, self.i - 1)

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
        start = self.i
        is_path, count = self.operand(), 1
        while self.not_in(start) or self.operator():
            if is_path and self.tokens[self.i - 1].text in ("+", "*"):
                raise Rejected("quantified paths are not allowed")
            start = self.i
            is_path = self.operand()
            count += 1
        self.depth -= 1
        return is_path and count == 1

    def not_in(self, start: int) -> bool:
        """`a.b NOT IN list`, which Cypher writes NOT a.b IN list. `start`: of the operand."""
        if not self.word("NOT") or self.peek(1).word != "IN":
            return False
        operand = self.tokens[start : self.i]
        before = self.tokens[start - 1]
        plain = [t.kind for t in operand] == ["name", "op", "name"] and operand[1].text == "."
        logical = before.word in ("WHERE", "AND", "OR", "XOR", "WHEN") or before.text == "("
        if not (self.repairing and plain and logical):
            raise Rejected("NOT goes before the value: write NOT a.b IN ['x', 'y']")
        word = self.peek()
        self.edits += [
            _Edit(operand[0].start, operand[0].start, "NOT "),
            _Edit(word.start, self.peek(1).start, ""),
        ]
        self.repairs.append("moved NOT in front of the value of IN")
        self.i += 2
        return True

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
            if stored and self.peek(1).kind == "name":
                self.known_property(self.labels.get(name), self.peek(1).text)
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
        if token.word == "MATCH":
            raise Rejected(INSTEAD["MATCH"])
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


class NotCompiled(Rejected):
    """Neo4j can't compile the query, such as a variable that WITH dropped. The reason comes from
    EXPLAIN, before anything runs: it is about the query's text and holds nothing stored, so the
    model may see it."""


def _compiler_reason(message: str | None) -> str:
    """Neo4j's first line, without the position in a text that the server has changed."""
    first = (message or "").strip().split("\n")[0]
    return re.sub(r"\s*\(line \d+, column \d+.*$", "", first)[:MAX_REASON].rstrip(". ")


async def run_generated(
    driver: AsyncDriver, query: str, run_id: str, row_cap: int = ROW_CAP
) -> tuple[list[dict[str, Any]], int]:
    """The rows, at most `row_cap`, and how many there were up to row_cap + 1.

    Raises NotCompiled if Neo4j can't compile it, Rejected if EXPLAIN finds it isn't read-only or
    if it needs too much time or memory, and GraphUnavailable if the graph can't be asked.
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
                try:
                    summary = await (
                        await transaction.run("EXPLAIN " + statement, parameters)
                    ).consume()
                except Neo4jError as error:
                    if error.code != "Neo.ClientError.Statement.SyntaxError":
                        raise
                    raise NotCompiled(
                        f"Neo4j can't compile it: {_compiler_reason(error.message)}"
                    ) from error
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
