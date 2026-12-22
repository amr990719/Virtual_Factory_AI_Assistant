"""The assistant: question → guard → plan → server checks → read-only tools → answer.

Nothing here can change the simulation or a database: there is no such tool. The simulation
never waits for the assistant, which only reads what has been committed.
"""

import asyncio
import logging
import re
import time
from collections import deque
from collections.abc import Callable, Sequence
from typing import Literal

from factory.contract import models as m
from factory.contract.requests import MAX_QUESTION_CHARS, ChatRequest
from factory.domain.enums import AssetType
from factory.graph.queries import GraphUnavailable

from . import guard
from .cypher import ROW_CAP, Rejected, run_generated, validate
from .llm import LlmPlanner, ModelError, Turn, graph_values
from .plan import MAX_ASSETS, MAX_WINDOW_S, NEEDS_ASSET, Intent, InvalidPlan, QueryPlan, check_plan
from .router import mentioned_assets, other_window, route, unclear_name, window
from .sessions import Session, Sessions
from .settings import AiSettings
from .sources import GraphState, Moment, Sources
from .tools import TOOLS, Ask, Reply, at, evidence

log = logging.getLogger(__name__)

SUGGESTED = (
    "Which machines currently have problems?",
    "Which sensors are abnormal, and what are their thresholds?",
    "Where is CNC-01, and who is responsible for it?",
    "What happened to CNC-01 during the last five simulated minutes?",
    "Why was CNC-01 stopped?",
    "When did the twin first suspect a problem with CNC-01, and what were the expected and "
    "actual temperatures?",
    "Which downstream assets depend on CONV-01?",
    "Which engineer is repairing CNC-01, and how long has it been down?",
)
DEMO_LABEL = "Demo mode: a deterministic intent router, not a language model"
GENERATED_LABEL = "Generated query (validated, read-only)"
REFUSED_LABEL = "Refused before any model was asked"
MAX_ASSETS_AT_ONCE = 3
ONLY_NOW = frozenset({Intent.MACHINE_STATUS, Intent.ABNORMAL_SENSORS})
WINDOWED = frozenset({Intent.EVENT_TIMELINE, Intent.TELEMETRY_TREND})

_PLURAL_ORDERS = re.compile(r"\bwork orders\b|\b(?:all|any|every)\b.*\b(?:repairs?|orders?)\b")
_PLURAL_KIND = re.compile(r"\b(?:cncs|cnc machines|robots|conveyors)\b")

Mode = Literal["DEMO", "LLM"]
Path = Literal["template", "generated_cypher", "none"]


class AssistantOff(Exception):
    """AI_MODE=off."""


class Busy(Exception):
    """Too many questions in the last minute."""


class Assistant:
    def __init__(
        self,
        settings: AiSettings,
        sources: Sources,
        planner: LlmPlanner | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.settings = settings
        self.sources = sources
        self.sessions = Sessions(clock)
        self._clock = clock
        self._asked: deque[float] = deque()
        self._model_slots = asyncio.Semaphore(settings.max_concurrent)
        self.planner = planner
        if planner is None and settings.llm_configured:
            self.planner = LlmPlanner(settings)
        self.problem = None
        if settings.mode == "llm" and self.planner is None:
            self.problem = "AI_MODE=llm needs AI_BASE_URL and AI_MODEL: demo mode is used instead"
        # The latest plans and generated queries that the server refused.
        self.rejections: deque[str] = deque(maxlen=200)
        self.assets = [a.id for a in sources.config.layout.assets]
        self.values = graph_values(sources.config)

    @property
    def mode(self) -> m.AiMode:
        if self.settings.mode == "off":
            return "UNAVAILABLE"
        return "LLM" if self.planner is not None else "DEMO"

    def info(self) -> m.AssistantInfo:
        mode = self.mode
        label = {
            "UNAVAILABLE": "The assistant is switched off",
            "DEMO": DEMO_LABEL,
            "LLM": f"LLM mode: {self.settings.model} plans, the server reads and answers",
        }[mode]
        return m.AssistantInfo(
            mode=mode,
            label=label,
            model=self.settings.model if mode == "LLM" else None,
            generated_cypher=mode == "LLM" and self.settings.allow_generated_cypher,
            max_question_chars=MAX_QUESTION_CHARS,
            suggested_questions=list(SUGGESTED),
            problem=self.problem,
        )

    async def close(self) -> None:
        if self.planner is not None:
            await self.planner.close()

    def _admit(self) -> None:
        now = self._clock()
        while self._asked and now - self._asked[0] > 60.0:
            self._asked.popleft()
        if len(self._asked) >= self.settings.max_questions_per_minute:
            raise Busy("too many questions in the last minute: try again shortly")
        self._asked.append(now)

    async def ask(self, request: ChatRequest) -> m.ChatAnswer:
        """Raises AssistantOff, Busy, UnknownRun or StoreUnavailable."""
        if self.mode == "UNAVAILABLE":
            raise AssistantOff("the assistant is switched off: AI_MODE=off")
        self._admit()
        session = self.sessions.get(request.session_id)
        answer = await self._answer(request, session)
        log.info(
            "question answered",
            extra={
                "mode": answer.mode,
                "path": answer.path,
                "outcome": answer.outcome,
                "intent": answer.intent,
                "chars": len(request.question),
            },
        )
        return answer

    async def _answer(self, request: ChatRequest, session: Session) -> m.ChatAnswer:
        mode: Mode = "LLM" if self.mode == "LLM" else "DEMO"
        result = _Result(session.session_id, mode)
        refusal = guard.check(request.question)
        if refusal is not None:
            result.outcome, result.answer = "REFUSED", refusal.reason
            result.suggestions = list(SUGGESTED[:3])
            return result.build(DEMO_LABEL if mode == "DEMO" else REFUSED_LABEL)
        run_id = str(request.run_id) if request.run_id else self.sources.active_run_id()
        if run_id is None:
            result.outcome, result.answer = "UNAVAILABLE", "No run has started yet."
            return result.build(self.info().label)
        now, snapshot, live = await self._now(run_id)
        result.run_id, result.now = run_id, now
        selected = request.selected_asset_id
        if selected is not None and selected not in self.assets:
            result.notes.append(f"The selected asset {selected} is unknown and was ignored.")
            selected = None
        named = mentioned_assets(request.question, self.assets)[0]
        unknown = [a for a in named if a not in self.assets]
        if unknown:
            missing = f"There is no {' or '.join(unknown)} in this factory"
            if len(unknown) == len(named):
                result.outcome = "UNSUPPORTED"
                result.answer = f"{missing}. Its assets are {', '.join(self.assets)}."
                return result.build(self._label(result))
            result.notes.append(f"{missing}: the answer leaves it out.")

        plan = await self._plan(request.question, selected, session, result)
        if plan.kind == "unsupported":
            result.outcome = "UNSUPPORTED"
            result.answer = (
                "I can't answer that from the factory's data. I answer questions about the "
                "machines, sensors, alerts, work orders and events of this run."
            )
            result.suggestions = list(SUGGESTED[:4])
            return result.build(self._label(result))
        graph = GraphState.of(self.sources.projection(), run_id, now.sequence)
        if plan.kind == "generated_cypher":
            assert plan.cypher is not None
            reply = await self._generated(plan.cypher, run_id, now, graph, result)
            if reply is not None:
                result.take(reply)
                self._remember(session, request.question, None, named, [])
                if reply.outcome != "ANSWERED":
                    return result.build(self._label(result))
                result.path = "generated_cypher"
                return result.build(GENERATED_LABEL)
            plan = route(request.question, self.assets, session.last_intent())
            result.mode = "DEMO"
            if plan.kind == "unsupported":
                result.outcome = "UNSUPPORTED"
                result.answer = "I couldn't find a safe way to answer that."
                result.suggestions = list(SUGGESTED[:4])
                return result.build(self._label(result))

        if guard.states_something(request.question):
            result.notes.append("I only read: nothing was changed or passed on.")
        assert plan.intent is not None
        result.intent = str(plan.intent)
        assets = self._resolve(plan, request.question, selected, session, result)
        if result.outcome == "CLARIFY":
            # Remembered, so that "CNC-01" is understood as the answer.
            self._remember(session, request.question, result.intent, [], [], plan.window_s)
            return result.build(self._label(result))
        window_s = plan.window_s
        if session.turns and session.turns[-1].window_s and window(request.question) is None:
            window_s = session.turns[-1].window_s  # it answers "Which asset do you mean?"
        elsewhere = other_window(request.question)
        if plan.intent in ONLY_NOW and (elsewhere or window(request.question) is not None):
            result.notes.append(
                "This is the state at the latest step, not over a period. For a period, ask what "
                "happened to one asset, for example during the last ten minutes."
            )
        if plan.intent in WINDOWED and elsewhere:
            window_s = MAX_WINDOW_S
            result.notes.append(
                "I can only look back from the latest step, not at a period of your choice: this "
                f"covers the last {MAX_WINDOW_S} s or the whole run."
            )
        result.path = "template"
        ask_for = (
            [assets[i : i + 1] for i in range(len(assets))]
            if plan.intent in NEEDS_ASSET and assets
            else [assets]
        )
        subjects: list[str] = []
        for chosen in ask_for[:MAX_ASSETS_AT_ONCE]:
            ask = Ask(self.sources, run_id, chosen, window_s, now, snapshot, graph, live)
            reply = await TOOLS[plan.intent](ask)
            result.take(reply)
            subjects += reply.subjects if reply.subjects is not None else chosen
        if plan.intent in NEEDS_ASSET:
            wanted = [a for a in named if a in self.assets] if plan.reference == "NAMED" else assets
            assets = assets[:MAX_ASSETS_AT_ONCE]
            left_out = [a for a in wanted if a not in assets]
            if left_out:
                result.notes.append(
                    f"I answer for at most {MAX_ASSETS_AT_ONCE} assets at once: "
                    f"{', '.join(left_out)} left out."
                )
        elif assets:
            left_out = [a for a in named if a in self.assets and a not in assets]
            if left_out:
                result.notes.append(
                    f"I read at most {MAX_ASSETS} named assets: {', '.join(left_out)} left out."
                )
        result.asset_ids = assets
        by_user = [a for a in [*named, selected] if a in assets]
        self._remember(session, request.question, str(plan.intent), by_user, subjects)
        return result.build(self._label(result))

    async def _now(self, run_id: str) -> tuple[Moment, m.Snapshot | None, bool]:
        """The latest committed step, the state there or before, and whether the run goes on."""
        live = self.sources.live_snapshot()
        if live is not None and live.run.run_id == run_id:
            return Moment(live.sequence, live.simulated_time_s), live, True
        run = await self.sources.history.run(run_id)
        snapshot = await self.sources.history.snapshot(run_id)
        return Moment(run.last_sequence, run.simulated_time_s), snapshot, False

    async def _plan(
        self, question: str, selected: str | None, session: Session, result: "_Result"
    ) -> QueryPlan:
        if self.planner is None:
            return route(question, self.assets, session.last_intent())
        generated = self.settings.allow_generated_cypher

        def refusal(cypher: str) -> str | None:
            """The validator's reason, which goes back to the model once. Only the reason:
            errors from running the query, and what it found, never do."""
            try:
                validate(cypher)
            except Rejected as error:
                self.rejections.append(f"cypher: {error}")
                result.notes.append(
                    f"The model's first query was rejected ({error}); it was asked once more."
                )
                return str(error)
            return None

        try:
            # The second request, if any, shares the time limit and the slot.
            async with asyncio.timeout(self.settings.timeout_s), self._model_slots:
                plan = await self.planner.plan(
                    question,
                    selected,
                    list(session.turns),
                    self.assets,
                    generated,
                    self.values,
                    refusal if generated else None,
                )
            check_plan(plan, set(self.assets), generated)
            return plan
        except InvalidPlan as error:
            self.rejections.append(f"plan: {error}")
            result.notes.append(
                f"The model's plan was rejected ({error}). The demo router answered instead."
            )
        except (ModelError, TimeoutError) as error:
            if isinstance(error, TimeoutError):
                error = ModelError(f"no answer within {self.settings.timeout_s:g} s")
            result.notes.append(
                f"The model couldn't be used ({error}). The demo router answered instead."
            )
        result.mode = "DEMO"
        return route(question, self.assets, session.last_intent())

    def _resolve(
        self,
        plan: QueryPlan,
        question: str,
        selected: str | None,
        session: Session,
        result: "_Result",
    ) -> list[str]:
        """The assets that the question is about, or a request for clarification."""
        earlier = list(session.last_assets())
        if plan.reference == "NAMED":
            return list(dict.fromkeys(plan.asset_ids))
        needs = plan.intent in NEEDS_ASSET
        name = unclear_name(question)
        if name is not None:
            return self._clarify(result, self.assets, name)
        if (
            plan.intent is Intent.REPAIR
            and plan.reference == "NONE"
            and _PLURAL_ORDERS.search(question.lower())
        ):
            return []  # "Are there any open work orders?"
        _, kinds = mentioned_assets(question, self.assets)
        if kinds and plan.reference == "NONE":
            # "the CNC": fine if the selection or the conversation has exactly one.
            wanted = {AssetType(k if k != "CONV" else "CONVEYOR") for k in kinds}
            known = [a for a in self.assets if self.sources.config.asset(a).type in wanted]
            if not needs and _PLURAL_KIND.search(question.lower()):
                return known  # "Are all robots ok?"
            context = [a for a in ([selected] if selected else []) + earlier if a in known]
            if len(set(context)) == 1:
                return context[:1]
            if needs or len(known) > 1:
                return self._clarify(result, known)
        if plan.reference == "SELECTED":
            candidates = [selected] if selected else earlier
        elif plan.reference == "PREVIOUS":
            candidates = earlier or ([selected] if selected else [])
        elif needs:
            candidates = [selected] if selected else earlier
        else:
            return []
        if not candidates:
            return self._clarify(result, self.assets)
        if needs and len(candidates) > 1:
            return self._clarify(result, candidates)
        return candidates

    def _clarify(
        self, result: "_Result", candidates: Sequence[str], name: str | None = None
    ) -> list[str]:
        result.outcome = "CLARIFY"
        listed = ", ".join(candidates[:10])
        meant = "" if name is None else f' by "{name}"'
        result.answer = f"Which asset do you mean{meant}? For example: {listed}."
        return []

    async def _generated(
        self, cypher: str, run_id: str, now: Moment, graph: GraphState, result: "_Result"
    ) -> Reply | None:
        try:
            query = validate(cypher)
        except Rejected as error:
            self.rejections.append(f"cypher: {error}")
            result.notes.append(f"The generated query was rejected: {error}.")
            return None
        if not graph.available:
            reply = Reply("The knowledge graph is unavailable, so the query couldn't run.")
            reply.outcome = "UNAVAILABLE"
            reply.notes.append(graph.note(now) or "")
            return reply
        try:
            (rows, seen), status = await self.sources.ask_graph(
                run_generated(self.sources.generated_driver, query, run_id)
            )
        except Rejected as error:
            self.rejections.append(f"cypher: {error}")
            result.notes.append(f"The generated query was rejected: {error}.")
            return None
        except GraphUnavailable as error:
            reply = Reply(f"The knowledge graph is unavailable: {error}")
            reply.outcome = "UNAVAILABLE"
            return reply
        state = GraphState.of(status, run_id, now.sequence)
        reply = Reply("")
        note = state.note(now)
        if note:
            reply.notes.append(note)
        moment = None
        if state.complete_to is not None:
            moment = Moment(state.complete_to, state.complete_to * self.sources.config.physics.dt_s)
        reply.evidence.append(
            evidence(
                "neo4j",
                "Generated query",
                query,
                {"run_id": run_id},
                rows,
                moment,
                "generated_cypher",
            )
        )
        # validate() lets one row more than ROW_CAP through, so that a cut-off shows here.
        cut_off = seen > ROW_CAP
        if cut_off:
            reply.notes.append(f"Only the first {len(rows)} rows are shown.")
        if not rows:
            reply.answer = "The validated query found nothing."
        else:
            lines = [", ".join(f"{k}: {_short(v)}" for k, v in row.items()) for row in rows[:10]]
            if cut_off:
                counted = (
                    f"at least {seen} rows, so the result was cut off; the first {len(rows)} "
                    f"are in the evidence, and the first {len(lines)} are"
                )
            else:
                more = f" ({len(rows) - 10} more in the evidence)" if len(rows) > 10 else ""
                counted = f"{len(rows)} row{'s' if len(rows) != 1 else ''}{more}"
            reply.answer = f"The validated query returned {counted}: " + "; ".join(lines) + "."
        reply.notes.append("A model wrote this query; the server checked it and ran it read-only.")
        return reply

    def _label(self, result: "_Result") -> str:
        if result.mode == "DEMO":
            return DEMO_LABEL
        if result.path == "none":
            return f"LLM mode: {self.settings.model} planned, no query was run"
        return f"LLM mode: {self.settings.model} planned, a server template answered"

    def _remember(
        self,
        session: Session,
        question: str,
        intent: str | None,
        named: Sequence[str],
        subjects: Sequence[str],
        window_s: int | None = None,
    ) -> None:
        """`window_s`: only for a question that still needs its asset."""
        named = tuple(dict.fromkeys(named))
        about = tuple(dict.fromkeys(subjects))
        session.turns.append(Turn(question[:200], intent, named, about, window_s))


def _short(value: object) -> str:
    text = str(value)
    return text if len(text) <= 80 else text[:77] + "..."


class _Result:
    """The answer while it is being put together."""

    def __init__(self, session_id: str, mode: Mode) -> None:
        self.session_id = session_id
        self.mode: Mode = mode
        self.path: Path = "none"
        self.outcome: Literal["ANSWERED", "CLARIFY", "REFUSED", "UNSUPPORTED", "UNAVAILABLE"] = (
            "ANSWERED"
        )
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
            (self.notes, reply.notes),
        ):
            mine += [line for line in more if line and line not in mine]
        self.evidence += reply.evidence

    def build(self, label: str) -> m.ChatAnswer:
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
            label=label,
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
