"""The specialists that the manager directs. Each does one job and reports back to it.

Two of them ask a language model: the query writer here, and the manager for the division of a
question. Neither ever gets stored data. The others are code: they decide what may run, read, and
write the answer, so none of that depends on a model.

| Agent | Job |
|---|---|
| safety | refuses requests to act, to write, and to reveal secrets |
| situation | finds the run, the moment and the machines that the question is about |
| reference | asks which machine is meant, when that is unclear |
| query_writer | writes one Cypher query for one task, and corrects it |
| query_checker | repairs unambiguous slips, and lets only valid read-only queries through |
| graph_reader | runs a checked query |
| router | plans without a model: demo mode, and the fallback when templates are allowed |
| standard_answers | answers with the server's own queries |
| records | reads what is recorded when a query found nothing |
| reporter | writes the answer from the evidence |
"""

import asyncio
import re
from collections import deque
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field, replace
from typing import Any

from factory.contract import models as m
from factory.domain.enums import AssetType
from factory.graph.queries import GraphUnavailable

from . import guard
from .case import Result, Situation, State, Status, Task
from .cypher import ROW_CAP, NotCompiled, Rejected, repair, run_generated, validate
from .llm import MAX_CORRECTIONS, LlmPlanner, ModelError, Turn
from .plan import MAX_ASSETS, MAX_WINDOW_S, NEEDS_ASSET, Intent, InvalidPlan, QueryPlan, check_plan
from .recorded import mostly_empty, recorded
from .router import mentioned_assets, other_window, route, unclear_name, window
from .sessions import Session
from .settings import AiSettings
from .sources import GraphState, Moment, Sources
from .tools import TOOLS, Ask, Reply, evidence
from .unstored import not_stored
from .waiting import WAITING, asks_about_waiting, waiting

DEMO_LABEL = "Demo mode: a deterministic intent router, not a language model"
GENERATED_LABEL = "Generated query (validated, read-only)"
REFUSED_LABEL = "Refused before any model was asked"
MAX_ASSETS_AT_ONCE = 3
ONLY_NOW = frozenset({Intent.MACHINE_STATUS, Intent.ABNORMAL_SENSORS})
WINDOWED = frozenset({Intent.EVENT_TIMELINE, Intent.TELEMETRY_TREND})
NOT_CHANGED = "I only read: nothing was changed or passed on."
# A request in words that the guard doesn't know ends as a question that nobody could translate.
# Nothing tells the two apart for certain, so every such answer says it.
IF_A_REQUEST = "If you asked for a change: I can only read, and nothing was changed."

_PLURAL_ORDERS = re.compile(r"\bwork orders\b|\b(?:all|any|every)\b.*\b(?:repairs?|orders?)\b")
_PLURAL_KIND = re.compile(r"\b(?:cncs|cnc machines|robots|conveyors)\b")
_OTHER_REFERENT = re.compile(
    r"\b(?:runs?|simulations?|twins?|models?|factories|factory|areas?|"
    r"machines?|assets?|cncs?|robots?|conveyors?|sensors?|engineers?|alerts?|alarms?|"
    r"(?:work )?orders?|jobs?|tickets?|events?|actions?|commands?|components?|buffers?|"
    r"workpieces?|parts?|production|equipment)\b"
)
# What `recorded` can say something about for the whole run, when no machine is named.
_INCIDENT = re.compile(
    r"\b(?:stop(?:s|ped|page)?|down(?:time)?|broke(?:n)?|breakdowns?|fail(?:s|ed|ures?)?|faults?|"
    r"jam(?:s|med)?|al(?:arm|ert)s?|repair(?:s|ed|ing)?|fix(?:ed|ing)?|jobs?|work orders?|"
    r"engineers?|technicians?|working on)\b"
)
# "The conveyor", but not "the conveyor that jammed", which says which one.
_ONE_OF_A_KIND = r"\b(?:the|this|that) (?:cnc|robot|conveyor)\b(?! (?:that|which|whose|with the)\b)"
# "What did the conveyor jam cost?" is about the jam. "Why did the conveyor jam?" and "Did the
# conveyor jam at 90 s?" are about the conveyor.
_ITS_FAULT = re.compile(
    r"\b(?:cnc|robot|conveyor) (?:(?:belt|bearing|motor|sensor|temperature|cooling) )?"
    r"(?:alarms?|alerts?|faults?|failures?|breakdowns?|stoppages?|repairs?|problems?|issues?|"
    r"jams?(?! ?(?:$|[?.!,;]|(?:again|at|in|on|during|before|after|this|today|up|and|or|so|"
    r"because|when|while|yet|now)\b)))\b"
)


@dataclass
class Agents:
    settings: AiSettings
    sources: Sources
    planner: LlmPlanner | None
    assets: list[str]
    values: str
    suggested: Sequence[str]
    mode_label: Callable[[], str]
    # The latest plans and generated queries that the server refused.
    rejections: deque[str] = field(default_factory=lambda: deque(maxlen=200))

    def __post_init__(self) -> None:
        self.model_slots = asyncio.Semaphore(self.settings.max_concurrent)

    # --- Before anything is planned ---

    async def safety(self, state: State) -> State:
        result = state["result"]
        refusal = guard.check(state["request"].question)
        if refusal is not None:
            result.outcome, result.answer = "REFUSED", refusal.reason
            result.suggestions = list(self.suggested[:3])
            result.label = DEMO_LABEL if result.mode == "DEMO" else REFUSED_LABEL
        return {"reports": ["safety"]}

    async def situation(self, state: State) -> State:
        request, result = state["request"], state["result"]
        report: State = {"reports": ["situation"]}
        run_id = str(request.run_id) if request.run_id else self.sources.active_run_id()
        if run_id is None:
            result.outcome, result.answer = "UNAVAILABLE", "No run has started yet."
            result.label = self.mode_label()
            return report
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
                result.label = self._label(result)
                return report
            result.notes.append(f"{missing}: the answer leaves it out.")
        turns = state["session"].turns
        about = named or ([selected] if selected else list(turns[-1].asset_ids if turns else ()))
        report["situation"] = Situation(
            run_id=run_id,
            now=now,
            snapshot=snapshot,
            live=live,
            graph=GraphState.of(self.sources.projection(), run_id, now.sequence),
            named=tuple(named),
            selected=selected,
            about=tuple([a for a in about if a in self.assets][:MAX_ASSETS_AT_ONCE]),
        )
        return report

    async def _now(self, run_id: str) -> tuple[Moment, m.Snapshot | None, bool]:
        """The latest committed step, the state there or before, and whether the run goes on."""
        live = self.sources.live_snapshot()
        if live is not None and live.run.run_id == run_id:
            return Moment(live.sequence, live.simulated_time_s), live, True
        run = await self.sources.history.run(run_id)
        snapshot = await self.sources.history.snapshot(run_id)
        return Moment(run.last_sequence, run.simulated_time_s), snapshot, False

    async def reference(self, state: State) -> State:
        """Only for Cypher-only mode: a template says itself whether it needs a machine."""
        situation, question = state["situation"], state["request"].question
        if not situation.named and situation.selected is None:
            candidates = self.unclear_reference(question, state["session"])
            if candidates:
                result = state["result"]
                _clarify(result, candidates)
                result.note(_unchanged(question))
                _remember(state["session"], question, None, [], [])
                result.label = "Cypher-only mode: clarification needed"
        return {"reports": ["reference"]}

    def unclear_reference(self, question: str, session: Session) -> Sequence[str]:
        """The machines that an explicitly singular reference may mean, if it's several."""
        text = guard.normalise(question)
        if _PLURAL_KIND.search(text) or re.search(
            r"\b(?:all|every|each|which|how many) (?:\w+ )?"
            r"(?:machines?|assets?|robots?|conveyors?|cncs?)\b",
            text,
        ):
            return []
        earlier = session.turns[-1].asset_ids if session.turns else ()
        reference = re.search(
            r"\b(?:it|its|this machine|that machine|(?:this|that|the selected) one)\b", text
        )
        if reference and not (
            _OTHER_REFERENT.search(text[: reference.start()])
            or self._names_an_engineer(text[: reference.start()])
            or re.search(r"\b(?:is|was|would) it (?:be )?(?:possible|true|correct|likely)\b", text)
            # "How much energy did it take per part?", but not "How long did it take to cool?"
            or re.search(r"\b(?:does|did|will) it take (?:per|for|on average)\b", text)
        ):
            if len(earlier) > 1:
                return earlier
            if not session.turns:
                return self.assets
        about_fault = _ITS_FAULT.search(text)
        if not about_fault and re.search(_ONE_OF_A_KIND, text):
            _, kinds = mentioned_assets(question, self.assets)
            if kinds and not _PLURAL_KIND.search(text):
                wanted = {AssetType(k if k != "CONV" else "CONVEYOR") for k in kinds}
                candidates = [a for a in self.assets if self.sources.config.asset(a).type in wanted]
                if len(candidates) > 1 and len(set(earlier) & set(candidates)) != 1:
                    return candidates
        return []

    def _names_an_engineer(self, text: str) -> bool:
        """ "What did Sara work on, and is it done?": "it" is the work."""
        return any(
            re.search(rf"\b{re.escape(e.name.lower())}\b", text)
            for e in self.sources.config.layout.engineers
        )

    # --- One query for each task. Several of these may work at the same time ---

    async def query_writer(self, state: State) -> State:
        """Asks the model for a plan or, after a refusal, for a corrected one."""
        assert self.planner is not None
        task, situation = state["task"], state["situation"]
        generated = self.settings.allow_generated_cypher
        if task.status is Status.REFUSED:
            assert task.conversation is not None and task.reason is not None
            body = self.planner.corrected(task.conversation, task.written, task.reason)
        else:
            body = self.planner.request(
                task.question,
                situation.selected,
                list(state["session"].turns),
                self.assets,
                generated,
                self.values,
                whole_question=None if task.whole else state["request"].question,
            )
        fallback = " The demo router answered instead." if self.settings.allow_templates else ""
        try:
            async with asyncio.timeout_at(state["deadline"]), self.model_slots:
                plan, written = await self.planner.answer(body)
            check_plan(plan, set(self.assets), generated)
            if plan.kind == "template" and not self.settings.allow_templates:
                raise InvalidPlan("templates are switched off")
        except InvalidPlan as error:
            self.rejections.append(f"plan: {error}")
            note = f"The model's plan was rejected ({error}).{fallback}"
        except (ModelError, TimeoutError) as error:
            if isinstance(error, TimeoutError):
                error = ModelError(f"no answer within {self.settings.timeout_s:g} s")
            note = f"The model couldn't be used ({error}).{fallback}"
        else:
            status = {
                "template": Status.STANDARD,
                "generated_cypher": Status.WRITTEN,
                "unsupported": Status.DECLINED,
            }[plan.kind]
            return _report(
                task, "query_writer", status=status, plan=plan, conversation=body, written=written
            )
        status = Status.FALLBACK if self.settings.allow_templates else Status.DECLINED
        return _report(task, "query_writer", status=status, plan=None, notes=(*task.notes, note))

    async def query_checker(self, state: State) -> State:
        """Nothing runs that this agent hasn't let through. The writer hears its reason to refuse
        a query, and Neo4j's if that can't compile it. Errors from running a query, and what it
        found, never go back."""
        task = state["task"]
        assert task.cypher is not None
        try:
            corrected, repairs = repair(task.cypher)
            query = validate(corrected)
        except Rejected as error:
            return self._refuse(task, "query_checker", error, again=True)
        notes = task.notes
        if repairs:
            listed = ", ".join(dict.fromkeys(repairs))
            notes += (f"The server corrected the model's query before checking it: {listed}.",)
        assert task.plan is not None
        plan = task.plan.model_copy(update={"cypher": corrected})
        changes = {"status": Status.CHECKED, "plan": plan, "query": query, "notes": notes}
        return _report(task, "query_checker", **changes)

    def _refuse(self, task: Task, agent: str, error: Rejected, *, again: bool) -> State:
        self.rejections.append(f"cypher: {error}")
        assert task.cypher is not None
        if again and len(task.refused) < MAX_CORRECTIONS and task.cypher not in task.refused:
            which = "next" if task.refused else "first"
            note = f"The model's {which} query was rejected ({error}); it was asked once more."
            return _report(
                task,
                agent,
                status=Status.REFUSED,
                reason=str(error),
                refused=(*task.refused, task.cypher),
                notes=(*task.notes, note),
            )
        status = Status.FALLBACK if self.settings.allow_templates else Status.INVALID
        note = f"The generated query was rejected: {error}."
        return _report(task, agent, status=status, notes=(*task.notes, note))

    async def graph_reader(self, state: State) -> State:
        task, situation = state["task"], state["situation"]
        assert task.query is not None
        if not situation.graph.available:
            reply = Reply("The knowledge graph is unavailable, so the query couldn't run.")
            reply.outcome = "UNAVAILABLE"
            reply.notes.append(situation.graph.note(situation.now) or "")
            return _report(task, "graph_reader", status=Status.ANSWERED, reply=reply)
        try:
            (rows, seen), status = await self.sources.ask_graph(
                run_generated(self.sources.generated_driver, task.query, situation.run_id)
            )
        except Rejected as error:
            # Only what Neo4j says about the text of the query may go back, not how it ran.
            again = isinstance(error, NotCompiled)
            return self._refuse(task, "graph_reader", error, again=again)
        except GraphUnavailable as error:
            reply = Reply(f"The knowledge graph is unavailable: {error}")
            reply.outcome = "UNAVAILABLE"
            return _report(task, "graph_reader", status=Status.ANSWERED, reply=reply)
        named = situation.named
        return _report(
            task,
            "graph_reader",
            status=Status.ANSWERED,
            reply=self._reply(task.query, rows, seen, status, situation),
            found_little=not rows or (bool(named) and mostly_empty(rows, named)),
        )

    def _reply(
        self,
        query: str,
        rows: list[dict[str, Any]],
        seen: int,
        status: m.ProjectionStatus,
        situation: Situation,
    ) -> Reply:
        state = GraphState.of(status, situation.run_id, situation.now.sequence)
        reply = Reply("")
        note = state.note(situation.now)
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
                {"run_id": situation.run_id},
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

    # --- Planning and answering without generated queries ---

    async def router(self, state: State) -> State:
        task = state["task"]
        if task.status is Status.FALLBACK:
            state["result"].mode = "DEMO"
        plan = route(task.question, self.assets, state["session"].last_intent())
        # INVALID keeps apart "the model's query wasn't safe" from "nobody understood it".
        failed = Status.INVALID if task.cypher else Status.DECLINED
        status = failed if plan.kind == "unsupported" else Status.STANDARD
        return _report(task, "router", status=status, plan=plan)

    async def standard_answers(self, state: State) -> State:
        """Only with templates, which plan one task at a time, so it may change the result."""
        task, situation, session = state["task"], state["situation"], state["session"]
        question, result, plan = task.question, state["result"], task.plan
        report = _report(task, "standard_answers", status=Status.ANSWERED)
        assert plan is not None and plan.intent is not None
        result.note(task.notes)
        if guard.states_something(question):
            result.notes.append(NOT_CHANGED)
        result.intent = str(plan.intent)
        named, selected = list(situation.named), situation.selected
        assets = self._resolve(plan, question, selected, session, result)
        if result.outcome == "CLARIFY":
            # Remembered, so that "CNC-01" is understood as the answer.
            _remember(session, question, result.intent, [], [], plan.window_s)
            result.label = self._label(result)
            return report
        window_s = plan.window_s
        if session.turns and session.turns[-1].window_s and window(question) is None:
            window_s = session.turns[-1].window_s  # it answers "Which asset do you mean?"
        elsewhere = other_window(question)
        if plan.intent in ONLY_NOW and (elsewhere or window(question) is not None):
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
            reply = await TOOLS[plan.intent](self._facts(situation, chosen, window_s))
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
        _remember(session, question, str(plan.intent), by_user, subjects)
        result.label = self._label(result)
        return report

    def _facts(
        self, situation: Situation, assets: Sequence[str], window_s: int | None = None
    ) -> Ask:
        s = situation
        return Ask(
            self.sources, s.run_id, list(assets), window_s, s.now, s.snapshot, s.graph, s.live
        )

    def _resolve(
        self,
        plan: QueryPlan,
        question: str,
        selected: str | None,
        session: Session,
        result: Result,
    ) -> list[str]:
        """The assets that the question is about, or a request for clarification."""
        earlier = list(session.last_assets())
        if plan.reference == "NAMED":
            return list(dict.fromkeys(plan.asset_ids))
        needs = plan.intent in NEEDS_ASSET
        name = unclear_name(question)
        if name is not None:
            return _clarify(result, self.assets, name)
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
                return _clarify(result, known)
        if plan.reference == "SELECTED":
            candidates = [selected] if selected else earlier
        elif plan.reference == "PREVIOUS":
            candidates = earlier or ([selected] if selected else [])
        elif needs:
            candidates = [selected] if selected else earlier
        else:
            return []
        if not candidates:
            return _clarify(result, self.assets)
        if needs and len(candidates) > 1:
            return _clarify(result, candidates)
        return candidates

    # --- The answer ---

    def wants_records(self, state: State) -> bool:
        """Whether the user needs stored facts beside what the queries found."""
        return self._found_too_little(state) or bool(self._may_wait(state))

    def _found_too_little(self, state: State) -> bool:
        tasks, situation = state["tasks"].values(), state["situation"]
        if any(t.found_little for t in tasks):
            return True
        text = guard.normalise(state["request"].question)
        return (
            not self.settings.allow_templates
            and any(t.status in (Status.DECLINED, Status.INVALID) for t in tasks)
            and bool(situation.about or _INCIDENT.search(text))
        )

    def _may_wait(self, state: State) -> list[str]:
        """The machines whose waiting may need its cause, which their own records don't have:
        those that the question is about, if it asks why, or if a query found one waiting."""
        tasks, situation = state["tasks"].values(), state["situation"]
        question = state["request"].question
        if self.settings.allow_templates and all(t.reply is None for t in tasks):
            return []
        rows = [
            row
            for t in tasks
            if t.reply is not None
            for e in t.reply.evidence
            for row in e.rows
            if any(isinstance(v, str) and v in WAITING for v in row.values())
        ]
        kinds = {k if k != "CONV" else "CONVEYOR" for k in mentioned_assets(question, [])[1]}
        about = list(situation.about) or [
            a for a in self.assets if self.sources.config.asset(a).type in kinds
        ]
        if not rows and not asks_about_waiting(question, about_a_machine=bool(about)):
            return []
        if not about and rows:
            shown = {v for row in rows for v in row.values() if isinstance(v, str)}
            return [a for a in self.assets if a in shown]
        return about or self.assets

    async def records(self, state: State) -> State:
        """What keeps a waiting machine waiting, then what is recorded about the machines."""
        situation, replies = state["situation"], []
        machines = self._may_wait(state)
        if machines:
            cause = await waiting(self._facts(situation, machines), state["request"].question)
            replies += [cause] if cause is not None else []
        if self._found_too_little(state):
            replies.append(await recorded(self._facts(situation, situation.about)))
        if not replies:
            return {"reports": ["records"], "records": None}
        both = replace(
            replies[0],
            answer=" ".join(r.answer for r in replies),
            evidence=[e for r in replies for e in r.evidence],
        )
        return {"reports": ["records"], "records": both}

    async def reporter(self, state: State) -> State:
        """Writes the answer from the evidence. No model reads it, before or after."""
        result, tasks = state["result"], list(state["tasks"].values())
        for task in tasks:
            result.note(task.notes)
        if len(tasks) == 1:
            self._report_one(state, tasks[0])
        else:
            self._report_parts(state, tasks)
        missing = not_stored(state["request"].question)
        if missing is not None:
            result.parts.append(missing)
        result.label = GENERATED_LABEL if result.path == "generated_cypher" else self._label(result)
        return {"reports": ["reporter"]}

    def _report_one(self, state: State, task: Task) -> None:
        result, situation, records = state["result"], state["situation"], state.get("records")
        question, session = state["request"].question, state["session"]
        cypher_only = not self.settings.allow_templates
        user_named = situation.named or ((situation.selected,) if situation.selected else ())
        if task.reply is not None:
            answered = task.reply.outcome == "ANSWERED"
            result.take(task.reply)
            if records is not None:
                result.take(records)
            _remember(
                session,
                question,
                None,
                user_named if cypher_only else situation.named,
                [],
                cypher=task.cypher if answered and cypher_only else None,
            )
            if answered:
                result.path = "generated_cypher"
                result.note(_unchanged(question))
            return
        result.outcome = "UNSUPPORTED"
        result.suggestions = list(self.suggested[:4])
        if task.status is Status.INVALID:
            failed = (
                "I couldn't find a valid read-only Cypher query for that question."
                if cypher_only
                else "I couldn't find a safe way to answer that."
            )
        else:
            failed = (
                "I couldn't translate that question into a query for the available graph data."
                if cypher_only
                else "I can't answer that from the factory's data. I answer questions about the "
                "machines, sensors, alerts, work orders and events of this run."
            )
            if cypher_only and not result.notes:
                # The next question may supply an asset omitted from an ambiguous question.
                # Only user-provided context is remembered for the model.
                _remember(session, question, None, user_named, [])
        result.answer = f"{failed} {IF_A_REQUEST}"
        if records is not None:
            result.take(records)

    def _report_parts(self, state: State, tasks: Sequence[Task]) -> None:
        """Each part under its own question, so that a part without an answer is plain to see."""
        result, situation, records = state["result"], state["situation"], state.get("records")
        answered = [t for t in tasks if t.reply is not None and t.reply.outcome == "ANSWERED"]
        for place, task in enumerate(tasks, 1):
            if task.reply is not None:
                reply = replace(task.reply, answer=f"{place}. {task.question} {task.reply.answer}")
                result.take(reply)
            else:
                result.parts.append(
                    f"{place}. {task.question} I couldn't answer this part from the available "
                    "graph data."
                )
        if answered:
            result.outcome, result.path = "ANSWERED", "generated_cypher"
            result.note(_unchanged(state["request"].question))
        elif not any(t.reply is not None for t in tasks):
            result.outcome = "UNSUPPORTED"
            result.parts.append(IF_A_REQUEST)
            result.suggestions = list(self.suggested[:4])
        if records is not None:
            result.take(records)
        _remember(
            state["session"],
            state["request"].question,
            None,
            situation.named or ((situation.selected,) if situation.selected else ()),
            [],
            cypher=answered[0].cypher if answered else None,
        )

    def _label(self, result: Result) -> str:
        if result.mode == "DEMO":
            return DEMO_LABEL
        if result.path == "none":
            return f"LLM mode: {self.settings.model} planned, no query was run"
        return f"LLM mode: {self.settings.model} planned, a server template answered"


def _report(task: Task, agent: str, **changes: Any) -> State:
    return {"reports": [agent], "tasks": {task.number: replace(task, **changes)}}


def _clarify(result: Result, candidates: Sequence[str], name: str | None = None) -> list[str]:
    result.outcome = "CLARIFY"
    listed = ", ".join(candidates[:10])
    meant = "" if name is None else f' by "{name}"'
    result.answer = f"Which asset do you mean{meant}? For example: {listed}."
    return []


def _remember(
    session: Session,
    question: str,
    intent: str | None,
    named: Sequence[str],
    subjects: Sequence[str],
    window_s: int | None = None,
    *,
    cypher: str | None = None,
) -> None:
    """`window_s`: only for a question that still needs its asset."""
    named = tuple(dict.fromkeys(named))
    about = tuple(dict.fromkeys(subjects))
    session.turns.append(Turn(question[:200], intent, named, about, window_s, cypher))


def _unchanged(question: str) -> list[str]:
    """For what may have been a request, although something was found: "CNC-03 looks hot, do
    something about it." A question needs no such note."""
    return [NOT_CHANGED] if "?" not in question and guard.states_something(question) else []


def _short(value: object) -> str:
    text = "none" if value is None else str(value)
    return text if len(text) <= 80 else text[:77] + "..."
