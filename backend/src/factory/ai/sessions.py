"""Bounded conversation context: a few recent questions per session, never the answers."""

import time
import uuid
from collections import OrderedDict, deque
from collections.abc import Callable
from dataclasses import dataclass, field

from .llm import Turn
from .plan import Intent

MAX_SESSIONS = 500
MAX_TURNS = 6
IDLE_S = 30 * 60.0


@dataclass
class Session:
    session_id: str
    turns: deque[Turn] = field(default_factory=lambda: deque(maxlen=MAX_TURNS))
    used_at: float = 0.0

    def last_assets(self) -> tuple[str, ...]:
        """The assets that the latest answered question was about."""
        for turn in reversed(self.turns):
            if turn.subjects:
                return turn.subjects
        return ()

    def last_intent(self) -> Intent | None:
        """For a question that only names another asset."""
        intent = self.turns[-1].intent if self.turns else None
        return None if intent is None else Intent(intent)


class Sessions:
    """Least recently used sessions are forgotten first, idle ones after IDLE_S."""

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._sessions: OrderedDict[str, Session] = OrderedDict()

    def get(self, session_id: str | None) -> Session:
        now = self._clock()
        for key in [k for k, s in self._sessions.items() if now - s.used_at > IDLE_S]:
            del self._sessions[key]
        if session_id is None:
            session_id = uuid.uuid4().hex
        session = self._sessions.pop(session_id, None) or Session(session_id)
        session.used_at = now
        self._sessions[session_id] = session
        while len(self._sessions) > MAX_SESSIONS:
            self._sessions.popitem(last=False)
        return session

    def __len__(self) -> int:
        return len(self._sessions)
