"""Work orders: one per fault episode, assigned from configuration and observed availability."""

from collections.abc import Callable
from dataclasses import dataclass, field

from factory.domain.commands import DispatchEngineer
from factory.domain.enums import EngineerPhase, FailureMode
from factory.domain.events import CLOSED_STATUSES, Priority, WorkOrderStatus, WorkOrderView
from factory.domain.knowledge import TwinKnowledge
from factory.domain.observation import ObservationFrame

URGENCY = {Priority.URGENT: 0, Priority.HIGH: 1, Priority.NORMAL: 2, Priority.LOW: 3}


@dataclass(slots=True)
class WorkOrder:
    work_order_id: str
    episode_id: str
    asset_id: str
    priority: Priority
    required_skill: str
    reason: str
    suspected: FailureMode | None
    created_at: float
    updated_at: float
    status: WorkOrderStatus = WorkOrderStatus.QUEUED
    engineer_id: str | None = None
    confirmed: list[FailureMode] = field(default_factory=list)
    repaired: list[FailureMode] = field(default_factory=list)
    visit_open: bool = False  # an engineer is out on this order and not home again yet

    @property
    def closed(self) -> bool:
        return self.status in CLOSED_STATUSES

    @property
    def remaining(self) -> list[FailureMode]:
        return [mode for mode in self.confirmed if mode not in self.repaired]

    def view(self) -> WorkOrderView:
        return WorkOrderView(
            self.work_order_id,
            self.episode_id,
            self.asset_id,
            self.priority,
            self.status,
            self.required_skill,
            self.reason,
            self.suspected,
            tuple(self.confirmed),
            tuple(self.repaired),
            self.engineer_id,
            self.created_at,
            self.updated_at,
        )


class MaintenancePlanner:
    def __init__(
        self,
        knowledge: TwinKnowledge,
        new_command_id: Callable[[], str],
        changed: Callable[[WorkOrder, str], None],
    ) -> None:
        self.knowledge = knowledge
        self.orders: dict[str, WorkOrder] = {}  # open, or with an engineer still out
        self._new_command_id = new_command_id
        self._changed = changed
        self._skills = {e.id: e.skills for e in knowledge.engineers}
        self._owner = {a: e.id for e in knowledge.engineers for a in e.responsible_for}
        self._types = {a.id: a.type for a in knowledge.assets}
        self._count = 0

    def open(
        self,
        episode_id: str,
        asset_id: str,
        priority: Priority,
        suspected: FailureMode | None,
        reason: str,
        now: float,
    ) -> WorkOrder:
        self._count += 1
        order = WorkOrder(
            work_order_id=f"WO-{self._count:04d}",
            episode_id=episode_id,
            asset_id=asset_id,
            priority=priority,
            required_skill=self._skill_for(suspected, asset_id),
            reason=reason,
            suspected=suspected,
            created_at=now,
            updated_at=now,
        )
        self.orders[order.work_order_id] = order
        self._changed(order, f"created: {reason}")
        return order

    def escalate(
        self,
        order: WorkOrder,
        priority: Priority,
        suspected: FailureMode | None,
        reason: str,
        now: float,
    ) -> None:
        """Raise an open order's priority, never lower it."""
        if URGENCY[priority] >= URGENCY[order.priority]:
            return
        order.priority = priority
        order.reason = reason
        if suspected is not None:
            order.suspected = suspected
            if order.status is WorkOrderStatus.QUEUED and not order.confirmed:
                order.required_skill = self._skill_for(suspected, order.asset_id)
        self._update(order, f"escalated to {priority}: {reason}", now)

    def _skill_for(self, suspected: FailureMode | None, asset_id: str) -> str:
        if suspected is not None:
            return self.knowledge.failures[suspected].required_skill
        return self.knowledge.policy.maintenance.default_skills[self._types[asset_id]]

    def _update(self, order: WorkOrder, note: str, now: float) -> None:
        order.updated_at = now
        self._changed(order, note)

    def set_status(self, order: WorkOrder, status: WorkOrderStatus, note: str, now: float) -> None:
        order.status = status
        self._update(order, note, now)
        self._forget_if_done(order)

    def reopen(
        self,
        order: WorkOrder,
        priority: Priority,
        suspected: FailureMode | None,
        reason: str,
        now: float,
    ) -> None:
        """Queue a closed order again: something was still wrong after the last visit."""
        order.priority = priority
        order.reason = reason
        order.suspected = suspected
        order.required_skill = self._skill_for(suspected, order.asset_id)
        self.orders[order.work_order_id] = order
        self.set_status(order, WorkOrderStatus.QUEUED, f"reopened: {reason}", now)

    # --- Progress of a visit ---

    def choose_repair(
        self, order: WorkOrder, findings: tuple[FailureMode, ...]
    ) -> FailureMode | None:
        """The first confirmed cause that this engineer can repair."""
        order.confirmed += [mode for mode in findings if mode not in order.confirmed]
        # A repaired cause that is found again needs another repair.
        order.repaired = [mode for mode in order.repaired if mode not in findings]
        skills = self._skills[order.engineer_id or ""]
        failures = self.knowledge.failures
        return next((m for m in order.remaining if failures[m].required_skill in skills), None)

    def end_visit(self, order: WorkOrder, now: float) -> None:
        """Close the order, or queue it again for the causes that are left."""
        if order.remaining:
            order.required_skill = self._skill_for(order.remaining[0], order.asset_id)
            causes = ", ".join(order.remaining)
            self.set_status(order, WorkOrderStatus.QUEUED, f"still to repair: {causes}", now)
        elif order.repaired:
            self.set_status(order, WorkOrderStatus.COMPLETED, "every confirmed cause repaired", now)
        else:
            self.set_status(order, WorkOrderStatus.NO_FAULT_FOUND, "inspection found nothing", now)

    def engineer_returned(self, order: WorkOrder) -> None:
        order.visit_open = False
        self._forget_if_done(order)

    def _forget_if_done(self, order: WorkOrder) -> None:
        if order.closed and not order.visit_open:
            self.orders.pop(order.work_order_id, None)

    # --- Assignment ---

    def assign(self, frame: ObservationFrame) -> list[DispatchEngineer]:
        """Most urgent first, then oldest. The responsible engineer is preferred."""
        free = {
            engineer_id
            for engineer_id, status in frame.engineers.items()
            if status.phase is EngineerPhase.HOME
        } - {o.engineer_id for o in self.orders.values() if o.visit_open}
        waiting = [
            o
            for o in self.orders.values()
            if o.status is WorkOrderStatus.QUEUED and not o.visit_open
        ]
        dispatches = []
        for order in sorted(waiting, key=lambda o: (URGENCY[o.priority], o.created_at)):
            engineer_id = self._pick(order, free)
            if engineer_id is None:
                continue
            free.remove(engineer_id)
            order.engineer_id = engineer_id
            order.visit_open = True
            owner = self._owner[order.asset_id] == engineer_id
            role = "responsible engineer" if owner else "free engineer with the skill"
            self.set_status(
                order,
                WorkOrderStatus.ASSIGNED,
                f"assigned to the {role}",
                frame.simulated_time,
            )
            dispatches.append(
                DispatchEngineer(
                    self._new_command_id(), order.work_order_id, engineer_id, order.asset_id
                )
            )
        return dispatches

    def _pick(self, order: WorkOrder, free: set[str]) -> str | None:
        eligible = [
            e.id
            for e in self.knowledge.engineers
            if e.id in free and order.required_skill in e.skills
        ]
        owner = self._owner[order.asset_id]
        return owner if owner in eligible else next(iter(eligible), None)

    def dispatch_failed(self, order: WorkOrder, reason: str, now: float) -> None:
        order.visit_open = False
        order.engineer_id = None
        self.set_status(order, WorkOrderStatus.QUEUED, f"dispatch rejected: {reason}", now)
