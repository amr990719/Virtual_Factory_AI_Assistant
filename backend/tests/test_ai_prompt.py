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
from factory.ai.llm import CYPHER_RULES, GRAPH_SCHEMA, graph_values, system_prompt
from factory.domain.config import FactoryConfig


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
    return [f"MATCH {q.strip()}" for q in text.split("MATCH") if q.strip()]


def between(text: str, start: str, end: str) -> str:
    return text.split(start, 1)[1].split(end, 1)[0]


def test_every_example_passes_the_validator() -> None:
    assert len(examples()) >= 2
    for query in examples():
        validate(query)


def test_the_described_labels_and_relationships_are_those_the_validator_knows() -> None:
    assert set(described_properties()) == set(LABELS)
    assert described_relationships() == TOPOLOGY_TYPES | RUN_TYPES


def test_the_validator_knows_each_relationship_between_the_labels_described() -> None:
    """ENDPOINTS decides which steps match nothing: it must be the graph the model is told of."""
    described = described_endpoints()
    assert len(described["IN_RUN"]) == 4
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


def test_the_values_come_from_the_configuration(config: FactoryConfig) -> None:
    values = graph_values(config)
    for name in (
        *[a.name for a in config.layout.areas],
        *[str(m) for m in config.failures.modes],
        *[e.name for e in config.layout.engineers],
        *[s for e in config.layout.engineers for s in e.skills],
        "SetCoolantBoost",
        "NO_FAULT_FOUND",
    ):
        assert re.search(rf"\b{re.escape(name)}\b", values), name
    assert "DEMO" not in values  # fault injection is never projected


def test_the_values_are_only_offered_with_generated_queries(config: FactoryConfig) -> None:
    values = graph_values(config)
    assert values in system_prompt(["CNC-01"], True, values)
    assert "Ahmed" not in system_prompt(["CNC-01"], False, values)
