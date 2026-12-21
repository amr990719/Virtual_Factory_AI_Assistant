"""What the assistant may read: committed state, history, the graph and the configuration."""

from collections.abc import Awaitable
from dataclasses import dataclass
from typing import Protocol

from neo4j import AsyncDriver

from factory.contract import models as m
from factory.domain.config import FactoryConfig
from factory.graph.queries import GraphQueries
from factory.persistence.history import History


class Sources(Protocol):
    """Read-only access. Nothing here can change the simulation or a database."""

    @property
    def config(self) -> FactoryConfig: ...

    @property
    def history(self) -> History: ...

    @property
    def graph(self) -> GraphQueries: ...

    @property
    def generated_driver(self) -> AsyncDriver:
        """For generated queries: least-privilege credentials where the edition has roles."""
        ...

    def active_run_id(self) -> str | None: ...

    def live_snapshot(self) -> m.Snapshot | None:
        """The latest committed step of the active run."""
        ...

    def projection(self) -> m.ProjectionStatus: ...

    async def ask_graph[T](self, query: Awaitable[T]) -> tuple[T, m.ProjectionStatus]:
        """The answer, and how far the graph was. Raises GraphUnavailable."""
        ...


@dataclass(frozen=True, slots=True)
class Moment:
    """How far a store had got."""

    sequence: int
    time_s: float


@dataclass(frozen=True, slots=True)
class GraphState:
    """How far the graph has got with one run."""

    available: bool
    complete_to: int | None  # the run is in the graph up to this step
    behind_steps: int | None
    error: str | None

    @staticmethod
    def of(status: m.ProjectionStatus, run_id: str, run_last: int) -> "GraphState":
        if not status.available:
            return GraphState(False, None, None, status.error)
        if status.run_id == run_id:
            complete = status.projected_sequence
            behind = None if complete is None else max(0, run_last - complete)
            return GraphState(True, complete, behind, None)
        # An earlier run: it stopped changing, so it is complete once nothing waits.
        if status.pending_changes == 0:
            return GraphState(True, run_last, 0, None)
        return GraphState(True, None, None, None)

    def note(self, now: Moment) -> str | None:
        if not self.available:
            return "The knowledge graph is unavailable" + (
                f" ({self.error})." if self.error else "."
            )
        if self.complete_to is None:
            return "The knowledge graph hasn't caught up with this run yet: it may be incomplete."
        if self.behind_steps:
            return (
                f"The knowledge graph is {self.behind_steps} steps behind: it is complete up to "
                f"step {self.complete_to}, the committed state is at step {now.sequence}."
            )
        return None
