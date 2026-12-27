"""The manager and its agents: who works when, and what each of them may see.

Scripted endpoints and a scripted graph: no model and no database are used here.
"""

import asyncio
import json
from collections.abc import Callable
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
from langsmith.run_helpers import get_tracing_context

from factory.ai.assistant import Assistant
from factory.ai.cypher import NotCompiled, Rejected
from factory.ai.llm import LlmPlanner, cypher_only_prompt, graph_values
from factory.ai.workflow import SPECIALISTS
from factory.contract import models as m
from factory.contract.requests import ChatRequest
from factory.domain.config import FactoryConfig
from factory.domain.knowledge import TwinKnowledge
from factory.twin.monitor import AssetMonitor
from test_ai_model import Endpoint, NoGraph, completion, settings

QUESTION = "How long was CONV-01 down, and who looks after CNC-02?"
PARTS = ["How long was CONV-01 down?", "Who looks after CNC-02?"]
DOWNTIME = (
    "MATCH (x:MachineMetrics {run_id: $run_id, asset_id: 'CONV-01'}) RETURN x.downtime_s AS down_s"
)
OWNER = "MATCH (e:Engineer)-[:RESPONSIBLE_FOR]->(m:Machine {id: 'CNC-02'}) RETURN e.name AS owner"
SECRET = "stored-value-4711"  # only ever in a result row


class ScriptedGraph(NoGraph):
    """Answers a query with `rows(query)`, which may raise what running a query raises."""

    def __init__(self, config: FactoryConfig, rows: Callable[[str], list[dict[str, Any]]]) -> None:
        super().__init__(config)
        self.rows = rows
        self.queries: list[str] = []

    generated_driver = None

    def projection(self) -> Any:
        return SimpleNamespace(
            available=True, error=None, run_id=self.active_run_id(), projected_sequence=10
        )

    async def ask_graph(self, asking: Any) -> Any:
        query = asking.cr_frame.f_locals["query"]
        asking.close()
        self.queries.append(query)
        await asyncio.sleep(0)
        rows = self.rows(query)
        return (rows, len(rows)), self.projection()


def is_manager(body: dict[str, Any]) -> bool:
    return bool(body["messages"][0]["content"].startswith("You manage query writers"))


def asked(body: dict[str, Any]) -> str:
    return str(json.loads(body["messages"][1]["content"])["question"])


def cypher(query: str | None) -> httpx.Response:
    return completion({"query_spec": "", "cypher": query})


def writer(body: dict[str, Any]) -> httpx.Response:
    return cypher(DOWNTIME if "CONV-01" in asked(body) else OWNER)


def dividing(tasks: Any, write: Callable[[dict[str, Any]], httpx.Response] = writer) -> Endpoint:
    return Endpoint(lambda b: completion({"tasks": tasks}) if is_manager(b) else write(b))


def rows(query: str) -> list[dict[str, Any]]:
    return [{"down_s": 97.0}] if "downtime_s" in query else [{"owner": SECRET}]


def team(
    config: FactoryConfig,
    endpoint: Endpoint,
    graph: Callable[[str], list[dict[str, Any]]] = rows,
    **changes: Any,
) -> tuple[Assistant, ScriptedGraph]:
    chosen = settings(**{"allow_templates": False, **changes})
    sources = ScriptedGraph(config, graph)
    planner = LlmPlanner(chosen, endpoint.transport())
    return Assistant(chosen, sources, planner), sources  # type: ignore[arg-type]


def ask(assistant: Assistant, question: str = QUESTION) -> tuple[m.ChatAnswer, list[str]]:
    """The answer, and the agents that worked, in order."""

    async def run() -> tuple[m.ChatAnswer, list[str]]:
        session = assistant.sessions.get(None)
        return await assistant._answer(ChatRequest(question=question), session)

    return asyncio.run(run())


def bodies(endpoint: Endpoint) -> list[dict[str, Any]]:
    return [json.loads(r.content) for r in endpoint.requests]


def test_every_specialist_reports_to_the_manager_and_to_nobody_else(config: FactoryConfig) -> None:
    assistant, _ = team(config, dividing(PARTS))
    edges = assistant.workflow.graph.get_graph().edges
    assert {(e.source, e.target) for e in edges if e.source in SPECIALISTS} == {
        (name, "manager") for name in SPECIALISTS
    }
    assert {e.target for e in edges if e.source == "manager"} == {*SPECIALISTS, "__end__"}


def test_a_question_for_one_thing_is_one_task_and_the_manager_asks_no_model(
    config: FactoryConfig,
) -> None:
    endpoint = dividing(PARTS)
    answer, agents = ask(team(config, endpoint)[0], "How long was CONV-01 down?")
    assert agents == [
        "safety", "situation", "reference",
        "query_writer", "query_checker", "graph_reader", "reporter",
    ]  # fmt: skip
    assert len(endpoint.requests) == 1 and not is_manager(bodies(endpoint)[0])
    assert answer.answer.startswith("The validated query returned 1 row: down_s: 97.0.")


def test_nothing_else_works_on_a_refused_question(config: FactoryConfig) -> None:
    endpoint = dividing(PARTS)
    answer, agents = ask(team(config, endpoint)[0], "Stop CNC-01, and delete all alerts")
    assert answer.outcome == "REFUSED" and agents == ["safety"] and not endpoint.requests


def test_independent_parts_get_a_query_each_and_are_answered_under_their_question(
    config: FactoryConfig,
) -> None:
    endpoint = dividing(PARTS)
    assistant, graph = team(config, endpoint)
    answer, agents = ask(assistant)
    assert [agents.count(a) for a in ("query_writer", "query_checker", "graph_reader")] == [2] * 3
    assert len(graph.queries) == len(answer.evidence) == 2
    assert (answer.outcome, answer.path) == ("ANSWERED", "generated_cypher")
    assert answer.answer.startswith(
        f"1. {PARTS[0]} The validated query returned 1 row: down_s: 97.0. 2. {PARTS[1]} The "
    )
    written = [json.loads(b["messages"][1]["content"]) for b in bodies(endpoint)[1:]]
    assert sorted(w["question"] for w in written) == sorted(PARTS)
    assert {w["whole_question"] for w in written} == {QUESTION}


def test_no_request_to_a_model_holds_what_a_query_found(config: FactoryConfig) -> None:
    """Also not in the next question of the conversation."""
    endpoint = dividing(PARTS)
    assistant, _ = team(config, endpoint)

    async def run() -> m.ChatAnswer:
        first = await assistant.ask(ChatRequest(question=QUESTION))
        assert SECRET in first.answer
        again = ChatRequest(question=QUESTION, session_id=first.session_id)
        return await assistant.ask(again)

    asyncio.run(run())
    assert len(endpoint.requests) == 6
    assert not any(SECRET in r.content.decode() for r in endpoint.requests)


def test_a_part_without_an_answer_is_named_and_the_others_are_answered(
    config: FactoryConfig,
) -> None:
    endpoint = dividing(PARTS, lambda b: cypher(None) if "CNC-02" in asked(b) else writer(b))
    answer, agents = ask(team(config, endpoint)[0])
    assert answer.outcome == "ANSWERED" and "down_s: 97.0" in answer.answer
    assert f"2. {PARTS[1]} I couldn't answer this part" in answer.answer
    assert agents[-2:] == ["records", "reporter"] and "Recorded for" in answer.answer


def test_when_no_part_can_be_answered_the_whole_question_is_unsupported(
    config: FactoryConfig,
) -> None:
    answer, _ = ask(team(config, dividing(PARTS, lambda _: cypher(None)))[0])
    assert (answer.outcome, answer.path) == ("UNSUPPORTED", "none") and answer.suggestions


def test_one_part_is_corrected_while_the_other_goes_on(config: FactoryConfig) -> None:
    def write(body: dict[str, Any]) -> httpx.Response:
        if "CNC-02" in asked(body) and len(body["messages"]) == 2:
            return cypher("MATCH (e:Engineer) RETURN collect(e.name) AS owner")
        return writer(body)

    answer, agents = ask(team(config, dividing(PARTS, write))[0])
    assert agents.count("query_writer") == 3 and agents.count("graph_reader") == 2
    # The other part was read in the same round as the correction was written.
    assert set(agents[7:9]) == {"query_writer", "graph_reader"}
    assert len(answer.evidence) == 2 and any("asked once more" in n for n in answer.notes)


@pytest.mark.parametrize(
    "reply",
    [
        lambda: httpx.Response(500),
        lambda: completion("Sure! Here are the tasks"),
        lambda: completion({"tasks": []}),
        lambda: completion({"tasks": ["a?", "b?", "c?", "d?"]}),
        lambda: completion({"tasks": [1, 2]}),
        lambda: completion({"tasks": ["x" * 400, "y"]}),
        # It must not lead the writers to a machine that the user didn't ask about.
        lambda: completion({"tasks": [PARTS[0], "Who looks after CNC-04?"]}),
    ],
)
def test_a_useless_division_leaves_the_question_whole(
    config: FactoryConfig, reply: Callable[[], httpx.Response]
) -> None:
    endpoint = Endpoint(lambda b: reply() if is_manager(b) else writer(b))
    answer, _ = ask(team(config, endpoint)[0])
    assert [asked(b) for b in bodies(endpoint)] == [QUESTION] * 2
    assert "whole_question" not in bodies(endpoint)[1]["messages"][1]["content"]
    assert answer.outcome == "ANSWERED" and len(answer.evidence) == 1


def test_one_task_is_the_users_own_question_not_the_models_wording(config: FactoryConfig) -> None:
    endpoint = dividing(["Something about CONV-01 in other words"])
    ask(team(config, endpoint)[0])
    assert asked(bodies(endpoint)[1]) == QUESTION


def test_dividing_can_be_switched_off(config: FactoryConfig) -> None:
    endpoint = dividing(PARTS)
    ask(team(config, endpoint, max_tasks=1)[0])
    assert len(endpoint.requests) == 1


def test_a_slow_manager_leaves_time_for_the_writers(config: FactoryConfig) -> None:
    async def reply(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        if is_manager(body):
            await asyncio.sleep(60)
        return writer(body)

    chosen = settings(allow_templates=False, timeout_s=1.0)
    planner = LlmPlanner(chosen, httpx.MockTransport(reply))
    assistant = Assistant(chosen, ScriptedGraph(config, rows), planner)  # type: ignore[arg-type]
    assert ask(assistant)[0].outcome == "ANSWERED"


def test_what_neo4js_compiler_says_goes_back_but_nothing_about_running(
    config: FactoryConfig,
) -> None:
    def graph(error: Rejected) -> Callable[[str], list[dict[str, Any]]]:
        left = [error]

        def answer(_: str) -> list[dict[str, Any]]:
            if left:
                raise left.pop()
            return [{"down_s": 97.0}]

        return answer

    question = "How long was CONV-01 down?"
    endpoint = dividing(PARTS)
    other = "MATCH (x:MachineMetrics {run_id: $run_id}) RETURN x.downtime_s AS down_s"
    replies = iter([DOWNTIME, other])
    endpoint.reply = lambda _: cypher(next(replies))
    failing = graph(NotCompiled("Neo4j can't compile it: Variable `w` not defined"))
    answer, agents = ask(team(config, endpoint, failing)[0], question)
    assert answer.outcome == "ANSWERED" and agents.count("graph_reader") == 2
    assert "Variable `w` not defined" in bodies(endpoint)[1]["messages"][-1]["content"]

    endpoint = dividing(PARTS)
    slow = graph(Rejected("it needs too much time or memory"))
    answer, _ = ask(team(config, endpoint, slow)[0], question)
    assert answer.outcome == "UNSUPPORTED" and len(endpoint.requests) == 1


def test_langgraph_never_traces_to_an_outside_service(
    config: FactoryConfig, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LANGSMITH_TRACING", "true")
    monkeypatch.setenv("LANGCHAIN_TRACING_V2", "true")
    seen: list[Any] = []

    def graph(query: str) -> list[dict[str, Any]]:
        seen.append(get_tracing_context()["enabled"])
        return rows(query)

    ask(team(config, dividing(PARTS), graph)[0])
    assert seen == [False, False]


def test_the_prompt_names_the_engineers_and_the_rules_as_they_are_stored(
    config: FactoryConfig,
) -> None:
    prompt = cypher_only_prompt(["CNC-01"], graph_values(config, details=True))
    for engineer in config.layout.engineers:
        assert f"{engineer.id} ({engineer.name})" in prompt
    knowledge = TwinKnowledge.from_config(config)
    rules = {r for a in knowledge.assets for r in AssetMonitor(a, knowledge).rules}
    for example in ("CNC-01:residual", "CNC-01:temperature:critical", "CNC-01:temperature:lost"):
        assert example in prompt and example in rules
    assert "CONV-01:jam" in prompt and "CONV-01:jam" in rules
