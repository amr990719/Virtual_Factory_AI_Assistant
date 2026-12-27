"""The model's instructions for generated queries agree with the validator and the graph.

A rule that the prompt states but the validator doesn't enforce, or the other way round, costs
answers: the model writes queries that are refused, or avoids ones that would pass.
test_ai_answers.py compares the described graph with a projected one.
"""

import re

import pytest

from factory.ai.cypher import (
    ENDPOINTS,
    FUNCTIONS,
    LABELS,
    RUN_TYPES,
    TOPOLOGY_TYPES,
    Rejected,
    validate,
)
from factory.ai.llm import (
    ADDITIONAL_CYPHER_EXAMPLES,
    ALL_DONE,
    COVERAGE_EXAMPLES,
    CYPHER_ONLY_EXAMPLES,
    CYPHER_RULES,
    GRAPH_SCHEMA,
    PAST_PROBLEMS,
    PAST_PROBLEMS_OF_ONE,
    YES_OR_NO,
    asks_about_past_problems,
    cypher_hints,
    cypher_only_prompt,
    graph_values,
    system_prompt,
)
from factory.domain.config import FactoryConfig
from factory.graph.schema import NODE_PROPERTIES, RUN_LABELS


def described_properties() -> dict[str, set[str]]:
    """Label → the properties that GRAPH_SCHEMA names for it."""
    nodes = GRAPH_SCHEMA.split("Relationships")[0]
    found = {}
    for label, text in re.findall(r"^- (\w+): (.*?)(?=^- |\Z)", nodes, re.M | re.S):
        text = re.sub(r"\([^)]*\)|\[[^\]]*\]", "", text)
        found[label] = {p.strip() for p in text.replace("\n", " ").split(",") if p.strip()}
    return found


def described_relationships() -> set[str]:
    return set(re.findall(r"\[:(\w+)\]", GRAPH_SCHEMA.split("Relationships")[1]))


def described_endpoints() -> dict[str, set[tuple[str, str]]]:
    """Relationship type → (start label, end label), as GRAPH_SCHEMA writes them."""
    text = GRAPH_SCHEMA.split("Relationships")[1]
    found: dict[str, set[tuple[str, str]]] = {}
    for start, name, end in re.findall(r"\((\w+)\)-\[:(\w+)\]->(?=\((\w+)\))", text):
        found.setdefault(name, set()).add((start, end))
    starts, end = re.findall(r"^(.*) also have \[:IN_RUN\] to their (\w+)\.$", text, re.M)[0]
    found["IN_RUN"] = {(s, end) for s in re.split(r", | and ", starts)}
    return found


def examples() -> list[str]:
    text = CYPHER_RULES.split("Examples:")[1]
    path_example = CYPHER_RULES.split("count of paths: ", 1)[1].split(". Use src/dst", 1)[0]
    return [
        *[f"MATCH {q.strip()}" for q in text.split("MATCH") if q.strip()],
        path_example,
        *ADDITIONAL_CYPHER_EXAMPLES,
    ]


def between(text: str, start: str, end: str) -> str:
    return text.split(start, 1)[1].split(end, 1)[0]


def test_every_example_passes_the_validator() -> None:
    assert len(examples()) >= 2
    prompt = system_prompt(["CNC-01"], True)
    for query in [*examples(), *(query for _, query in COVERAGE_EXAMPLES)]:
        assert query in prompt
        validate(query)


def test_cypher_only_prompt_has_valid_examples_and_no_template_intents() -> None:
    prompt = cypher_only_prompt(["CNC-01"])
    assert "MACHINE_STATUS" not in prompt
    assert "generated_cypher" not in prompt
    for _, query in (*CYPHER_ONLY_EXAMPLES, *COVERAGE_EXAMPLES):
        assert query in prompt
        validate(query)


@pytest.mark.parametrize(
    ("question", "past"),
    [
        ("Did CNC-01 have any problems in this run?", True),
        ("Which machines have had problems so far?", True),
        ("was there anything wrong with cnc 3 earlier", True),
        ("Has CNC-05 been running without problems the whole time?", True),
        ("Has CNC-01 been fine up to now?", True),
        ("Which machines currently have problems?", False),
        ("Is there still a problem with CNC-03?", False),
        ("Is anything wrong right now?", False),
        ("Why did CNC-01 fail?", False),
        ("Who repaired the fault on CNC-03?", False),
        ("Which machines were stopped?", False),
        ("What did Sara work on, what was the fault, and is it done?", False),
    ],
)
def test_problems_of_the_whole_run_are_told_from_those_of_now(question: str, past: bool) -> None:
    """The app said that a repaired machine had had no problems: it had looked at now only."""
    assert asks_about_past_problems(question.lower()) is past
    assert (PAST_PROBLEMS in cypher_hints(question)) is past
    assert (PAST_PROBLEMS_OF_ONE in cypher_hints(question)) is past


def test_yes_or_no_questions_get_a_query_that_counts() -> None:
    for query in (YES_OR_NO, ALL_DONE, PAST_PROBLEMS, PAST_PROBLEMS_OF_ONE):
        validate(query)
    assert YES_OR_NO in cypher_hints("Has anyone been sent to look at CNC-01 yet?")
    assert YES_OR_NO not in cypher_hints("Who was sent to CNC-01?")


@pytest.mark.parametrize(
    "query",
    [
        "MATCH (m:Machine) RETURN true AS found UNION RETURN false AS found",
        "MATCH (m:Machine) RETURN true AS found UNION WITH false AS found RETURN found",
        "WITH false AS found RETURN found UNION MATCH (m:Machine) RETURN true AS found",
        "MATCH (m:Machine) RETURN EXISTS { MATCH (m)<-[:MONITORS]-(s:Sensor) } AS found",
    ],
)
def test_a_wrong_yes_or_no_query_is_told_to_count(query: str) -> None:
    """With a constant part the rows would say yes and no at once."""
    with pytest.raises(Rejected, match=r"RETURN count\(x\) > 0 AS found"):
        validate(query)


def test_the_described_labels_and_relationships_are_those_the_validator_knows() -> None:
    assert set(described_properties()) == set(LABELS)
    assert {label: set(properties) for label, properties in NODE_PROPERTIES.items()} == (
        described_properties()
    )
    assert described_relationships() == TOPOLOGY_TYPES | RUN_TYPES


def test_the_validator_knows_each_relationship_between_the_labels_described() -> None:
    """ENDPOINTS decides which steps match nothing: it must be the graph the model is told of."""
    described = described_endpoints()
    assert len(described["IN_RUN"]) == len(RUN_LABELS) - 1
    assert {name: set(pairs) for name, pairs in ENDPOINTS.items()} == described


def test_the_listed_functions_are_exactly_the_allowed_ones() -> None:
    listed = between(CYPHER_RULES, "Functions, only:", "as (x IN list")
    words = {w.lower() for w in re.findall(r"[A-Za-z]+", listed)} - {"and", "or"}
    assert words == FUNCTIONS


def test_paths_of_several_steps_are_described_as_the_validator_allows_them() -> None:
    listed = between(CYPHER_RULES, "allowed only along", "with an upper bound")
    assert set(re.findall(r"[A-Z_]{4,}", listed)) == TOPOLOGY_TYPES
    validate("MATCH (a:Machine {id: 'CONV-01'})-[:FEEDS*1..3]->(b:Machine) RETURN b.id AS id")
    validate("MATCH (a:Sensor)-[:MONITORS]-(m:Machine) RETURN a.id AS id")  # no direction


@pytest.mark.parametrize(
    "query",
    [
        "MATCH (m:Machine) RETURN m.id AS id SKIP 1",
        "MATCH (m:Machine) WHERE EXISTS { (m)-[:FEEDS]->(:Machine) } RETURN m.id AS id",
        "MATCH (m:`Machine`) RETURN m.id AS id",
        "MATCH (m:Machine) WHERE m:Machine RETURN m.id AS id",
        "MATCH (m:Machine) RETURN m {.id} AS m",
        "MATCH (m:Machine) RETURN id(m) AS id",
        "MATCH (m:Machine) RETURN split(m.id, '-') AS parts",
        "MATCH p = (a:Machine)-[:FEEDS*1..2]->(b:Machine) RETURN nodes(p) AS path",
        "MATCH (m:Machine) RETURN collect(m.id) AS ids",
        "MATCH (m:Machine) WHERE m.id =~ 'CNC.*' RETURN m.id AS id",
        "MATCH (a:Alert) RETURN a.alert_id AS id",  # a run node without the run
        "MATCH (m:Machine)-[:FEEDS*]->(b:Machine) RETURN b.id AS id",  # no upper bound
    ],
)
def test_what_the_prompt_forbids_is_refused(query: str) -> None:
    with pytest.raises(Rejected):
        validate(query)


def test_only_writes_are_refused_as_writes() -> None:
    with pytest.raises(Rejected, match="must only read"):
        validate("MATCH (m:Machine) DETACH DELETE m")
    with pytest.raises(Rejected, match="not allowed in a generated query") as refused:
        validate("MATCH (m:Machine) RETURN m.id AS id SKIP 1")
    assert "must only read" not in str(refused.value)


@pytest.mark.parametrize(
    ("query", "reason"),
    [
        ("MATCH (m:Machine {run_id: $run_id}) RETURN m.id", "shared topology"),
        ("MATCH (m:Machine) WHERE m.run_id = $run_id RETURN m.id", "shared topology"),
        ("MATCH (m:Machine {id: $run_id}) RETURN m.id", "identifies the simulation run"),
        (
            "MATCH (c:ControlAction {run_id: $run_id}) RETURN c.kind AS kind",
            "ControlAction has no property 'kind'",
        ),
        ("MATCH (m:Machine) RETURN m.type, count(m) GROUP BY m.type", "remove GROUP BY"),
        (
            "MATCH (a:Alert {run_id: $run_id})-[:AFFECTS]->(m:Machine)-[:LOCATED_IN]->(a:Area) "
            "RETURN m.id",
            "already names a node with label Alert",
        ),
    ],
)
def test_schema_and_grouping_errors_have_actionable_feedback(query: str, reason: str) -> None:
    with pytest.raises(Rejected, match=reason):
        validate(query)


def test_the_values_come_from_the_configuration(config: FactoryConfig) -> None:
    values = graph_values(config)
    for name in (
        *[a.name for a in config.layout.areas],
        *[str(m) for m in config.failures.modes],
        *[e.name for e in config.layout.engineers],
        *[s for e in config.layout.engineers for s in e.skills],
        *[s for mode in config.failures.modes.values() for s in mode.symptoms],
        "SetCoolantBoost",
        "NO_FAULT_FOUND",
    ):
        assert re.search(rf"\b{re.escape(name)}\b", values), name
    assert "DEMO" not in values  # fault injection is never projected


def test_only_cypher_only_mode_names_events_and_buffers(config: FactoryConfig) -> None:
    more = graph_values(config, details=True)
    assert more.startswith(graph_values(config))
    prompt = cypher_only_prompt(["CNC-01"], more)
    for name in ("MaintenanceProgress", "ENGINEER_ARRIVED", "ASSEMBLY-BUFFER", "ROBOT-01-OUT"):
        assert name in more.removeprefix(graph_values(config)) and name in prompt
    assert "CONV-01-OUT" not in more  # a conveyor has no output buffer
    assert "Facts about what is stored" in prompt
    assert "Facts about what is stored" not in system_prompt(["CNC-01"], True, more)


def test_the_values_are_only_offered_with_generated_queries(config: FactoryConfig) -> None:
    values = graph_values(config)
    assert values in system_prompt(["CNC-01"], True, values)
    assert "Ahmed" not in system_prompt(["CNC-01"], False, values)
