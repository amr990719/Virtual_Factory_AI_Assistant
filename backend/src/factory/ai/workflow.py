"""The assistant's agents as a LangGraph graph: a manager, and the specialists around it.

Every specialist has one edge, back to the manager. The manager names the next one, or several
that work at the same time on different tasks.
"""

from typing import Any

from langgraph.graph import START, StateGraph
from langgraph.graph.state import CompiledStateGraph
from langsmith.run_helpers import tracing_context

from factory.contract.requests import ChatRequest

from .agents import Agents
from .case import Result, State
from .manager import Manager
from .sessions import Session

SPECIALISTS = (
    "safety",
    "situation",
    "reference",
    "query_writer",
    "query_checker",
    "graph_reader",
    "router",
    "standard_answers",
    "records",
    "reporter",
)
# Far above what a question can take (about 27 with every correction): it only stops a mistake in
# the manager from going round for ever.
MAX_STEPS = 60


class Workflow:
    def __init__(self, agents: Agents) -> None:
        self.agents = agents
        self.manager = Manager(agents)
        self.graph = self._compile(self.manager)

    def _compile(self, manager: Manager) -> CompiledStateGraph[State, None, State, State]:
        graph = StateGraph(State)
        graph.add_node("manager", manager.__call__, destinations=(*SPECIALISTS, "__end__"))
        graph.add_edge(START, "manager")
        for name in SPECIALISTS:
            graph.add_node(name, getattr(self.agents, name))
            graph.add_edge(name, "manager")
        return graph.compile()

    async def run(self, request: ChatRequest, session: Session, result: Result) -> list[str]:
        """Fills in `result`, and returns the agents that worked, in order."""
        start: Any = {"request": request, "session": session, "result": result}
        # LangGraph would send questions and rows to LangSmith if the environment asked for it.
        with tracing_context(enabled=False):
            state = await self.graph.ainvoke(start, {"recursion_limit": MAX_STEPS})
        return list(state["reports"])
