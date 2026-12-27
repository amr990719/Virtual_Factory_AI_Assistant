"""What the agents work on: one question, its tasks, and the answer while it is put together.

The state holds live objects, such as the session, so the workflow has no checkpointer: a question
that is interrupted is asked again.
"""

import operator
from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum
from typing import Annotated, Any, Literal, TypedDict

from factory.contract import models as m
from factory.contract.requests import ChatRequest

from .plan import QueryPlan
from .sessions import Session
from .sources import GraphState, Moment
from .tools import Reply, at

Mode = Literal["DEMO", "LLM"]
Path = Literal["template", "generated_cypher", "none"]


class Status(StrEnum):
    """What a task needs next, or how it ended. The manager sends it to an agent accordingly."""

    NEW = "new"
    WRITTEN = "written"  # it has a query that the checker hasn't seen
    REFUSED = "refused"  # the checker sent the query back with a reason
    CHECKED = "checked"  # the query may run
    STANDARD = "standard"  # one of the server's own queries answers it
    FALLBACK = "fallback"  # the model couldn't do it, and the router may
    # The end of a task:
    ANSWERED = "answered"  # `reply` says what the graph returned, or that it's unavailable
    DECLINED = "declined"  # no query can answer it, or none was written
    INVALID = "invalid"  # no query passed the checks


@dataclass(frozen=True, slots=True)
class Task:
    """One question for one query. A question in several parts has one task for each."""

    number: int
    question: str
    whole: bool = True  # the user's own question, not a part of it
    status: Status = Status.NEW
    conversation: dict[str, Any] | None = None  # the request to the model so far
    written: str | None = None  # the model's last message in it
    plan: QueryPlan | None = None
    query: str | None = None  # checked
    reason: str | None = None  # why the checker refused the last query
    refused: tuple[str, ...] = ()
    notes: tuple[str, ...] = ()
    reply: Reply | None = None
    found_little: bool = False  # nothing, or hardly any values

    @property
    def cypher(self) -> str | None:
        return None if self.plan is None else self.plan.cypher


@dataclass(frozen=True, slots=True)
class Situation:
    """The run, the moment and the machines that the question is about."""

    run_id: str
    now: Moment
    snapshot: m.Snapshot | None
    live: bool
    graph: GraphState
    named: tuple[str, ...]  # in the question, known or not
    selected: str | None
    about: tuple[str, ...]  # named, selected, or those of the question before


class Result:
    """The answer while it is being put together. Only agents that work alone change it: those
    that work at the same time return their own task."""

    def __init__(self, session_id: str, mode: Mode) -> None:
        self.session_id = session_id
        self.mode: Mode = mode
        self.path: Path = "none"
        self.outcome: Literal["ANSWERED", "CLARIFY", "REFUSED", "UNSUPPORTED", "UNAVAILABLE"] = (
            "ANSWERED"
        )
        self.label: str | None = None  # set when the answer is complete
        self.intent: str | None = None
        self.asset_ids: list[str] = []
        self.answer = ""
        self.parts: list[str] = []
        self.observed: list[str] = []
        self.inferred: list[str] = []
        self.simulator_only: list[str] = []
        self.notes: list[str] = []
        self.suggestions: list[str] = []
        self.evidence: list[m.Evidence] = []
        self.run_id: str | None = None
        self.now: Moment | None = None

    def take(self, reply: Reply) -> None:
        self.parts.append(reply.answer)
        if reply.outcome != "ANSWERED":
            self.outcome = reply.outcome
        for mine, more in (
            (self.observed, reply.observed),
            (self.inferred, reply.inferred),
            (self.simulator_only, reply.simulator_only),
        ):
            mine += [line for line in more if line and line not in mine]
        self.note(reply.notes)
        self.evidence += reply.evidence

    def note(self, lines: Sequence[str]) -> None:
        self.notes += [n for n in dict.fromkeys(lines) if n and n not in self.notes]

    def build(self) -> m.ChatAnswer:
        assert self.label is not None
        answer = " ".join(p for p in [self.answer, *self.parts] if p)
        if self.run_id is not None and self.now is not None and self.outcome == "ANSWERED":
            answer += (
                f" (Run {self.run_id}, as of {at(self.now.time_s)}, step {self.now.sequence}.)"
            )
        return m.ChatAnswer(
            session_id=self.session_id,
            mode=self.mode,
            path=self.path,
            outcome=self.outcome,
            label=self.label,
            intent=self.intent,
            asset_ids=self.asset_ids,
            answer=answer,
            observed=self.observed,
            inferred=self.inferred,
            simulator_only=self.simulator_only,
            notes=self.notes,
            run_id=self.run_id,
            as_of_sequence=None if self.now is None else self.now.sequence,
            as_of_time_s=None if self.now is None else self.now.time_s,
            suggestions=self.suggestions,
            evidence=self.evidence,
        )


def newer(tasks: dict[int, Task], changed: dict[int, Task]) -> dict[int, Task]:
    """Agents that work at the same time return one task each: they are put together here."""
    return {**tasks, **changed}


class State(TypedDict, total=False):
    request: ChatRequest
    session: Session
    result: Result
    situation: Situation
    reports: Annotated[list[str], operator.add]  # the agents that have reported, in order
    tasks: Annotated[dict[int, Task], newer]
    task: Task  # only in what the manager sends to an agent that works on one task
    deadline: float  # of the event loop's clock, for all requests to the model together
    records: Reply | None
