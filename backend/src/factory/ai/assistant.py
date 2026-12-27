"""The assistant: who may ask, how often, and in which mode. The agents do the rest.

`workflow.py` puts them together: question → safety → situation → tasks → checked queries → answer.
Nothing here can change the simulation or a database: there is no such tool. The simulation
never waits for the assistant, which only reads what has been committed.
"""

import logging
import time
from collections import deque
from collections.abc import Callable

from factory.contract import models as m
from factory.contract.requests import MAX_QUESTION_CHARS, ChatRequest

from .agents import DEMO_LABEL, GENERATED_LABEL, REFUSED_LABEL, Agents
from .case import Mode, Result
from .llm import LlmPlanner, graph_values
from .sessions import Session, Sessions
from .settings import AiSettings
from .sources import Sources
from .workflow import Workflow

__all__ = [
    "DEMO_LABEL",
    "GENERATED_LABEL",
    "REFUSED_LABEL",
    "Assistant",
    "AssistantOff",
    "Busy",
]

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
CYPHER_SUGGESTED = (
    "Which machines currently have problems?",
    "Which sensors are currently abnormal, and what are their thresholds?",
    "Where is CNC-01, and who is responsible for it?",
    "How many alarms were raised per severity in this run?",
    "Which machines are being run slowed down?",
    "Which work orders are assigned to each engineer?",
    "Which downstream assets depend on CONV-01?",
    "What were the last five control actions, newest first?",
)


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
        self.planner = planner
        if planner is None and settings.llm_configured:
            self.planner = LlmPlanner(settings)
        self.problem = None
        if (
            not settings.allow_templates
            and settings.mode != "off"
            and (self.planner is None or not settings.allow_generated_cypher)
        ):
            self.problem = (
                "Cypher-only mode needs AI_MODE=llm, AI_BASE_URL, AI_MODEL and "
                "AI_ALLOW_GENERATED_CYPHER=true"
            )
        elif settings.mode == "llm" and self.planner is None:
            self.problem = "AI_MODE=llm needs AI_BASE_URL and AI_MODEL: demo mode is used instead"
        self.suggested = SUGGESTED if settings.allow_templates else CYPHER_SUGGESTED
        self.assets = [a.id for a in sources.config.layout.assets]
        self.agents = Agents(
            settings,
            sources,
            self.planner,
            assets=self.assets,
            values=graph_values(sources.config, details=not settings.allow_templates),
            suggested=self.suggested,
            mode_label=lambda: self.info().label,
        )
        self.workflow = Workflow(self.agents)

    @property
    def rejections(self) -> deque[str]:
        """The latest plans and generated queries that the server refused."""
        return self.agents.rejections

    @property
    def mode(self) -> m.AiMode:
        if self.settings.mode == "off" or (
            not self.settings.allow_templates
            and (self.planner is None or not self.settings.allow_generated_cypher)
        ):
            return "UNAVAILABLE"
        return "LLM" if self.planner is not None else "DEMO"

    def info(self) -> m.AssistantInfo:
        mode = self.mode
        label = {
            "UNAVAILABLE": (
                "The assistant is unavailable" if self.problem else "The assistant is switched off"
            ),
            "DEMO": DEMO_LABEL,
            "LLM": (
                f"LLM mode: {self.settings.model} plans, the server reads and answers"
                if self.settings.allow_templates
                else f"Cypher-only mode: {self.settings.model} generates read-only graph queries"
            ),
        }[mode]
        return m.AssistantInfo(
            mode=mode,
            label=label,
            model=self.settings.model if mode == "LLM" else None,
            generated_cypher=mode == "LLM" and self.settings.allow_generated_cypher,
            max_question_chars=MAX_QUESTION_CHARS,
            suggested_questions=list(self.suggested),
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
            raise AssistantOff(self.problem or "the assistant is switched off: AI_MODE=off")
        self._admit()
        session = self.sessions.get(request.session_id)
        answer, reports = await self._answer(request, session)
        log.info(
            "question answered",
            extra={
                "mode": answer.mode,
                "path": answer.path,
                "outcome": answer.outcome,
                "intent": answer.intent,
                "chars": len(request.question),
                "agents": reports,
            },
        )
        return answer

    async def _answer(
        self, request: ChatRequest, session: Session
    ) -> tuple[m.ChatAnswer, list[str]]:
        mode: Mode = "LLM" if self.mode == "LLM" else "DEMO"
        result = Result(session.session_id, mode)
        reports = await self.workflow.run(request, session, result)
        return result.build(), reports
