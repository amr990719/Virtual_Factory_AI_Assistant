"""One read-only tool per kind of question. Each gathers evidence and writes the answer from it.

Statements are sorted into what was observed (sensors, states, engineers' reports), what the
twin inferred (alerts, expectations, suspected causes, decisions) and what only the simulator
knows (a demo user's injected fault). Strings read from a store are data, shown as they are.
"""

from collections import deque
from collections.abc import Awaitable, Callable, Iterable, Sequence
from dataclasses import dataclass, field, replace
from typing import Any, Literal

from factory.contract import models as m
from factory.domain.enums import OperatingState
from factory.domain.events import CLOSED_STATUSES, Health
from factory.graph import queries as q
from factory.graph.queries import GraphUnavailable
from factory.graph.schema import topology

from .plan import Intent
from .sources import GraphState, Moment, Sources

MAX_ROWS_SHOWN = 50
MAX_LINES = 12

LOCATION: Any = """
MATCH (m:Machine {id: $asset_id})-[:LOCATED_IN]->(area:Area)
OPTIONAL MATCH (e:Engineer)-[:RESPONSIBLE_FOR]->(m)
RETURN m.id AS asset_id, m.type AS type, area.id AS area_id, area.name AS area,
       e.id AS engineer_id, e.name AS engineer, e.skills AS skills
ORDER BY engineer_id LIMIT $limit
"""

Outcome = Literal["ANSWERED", "CLARIFY", "REFUSED", "UNSUPPORTED", "UNAVAILABLE"]


@dataclass
class Reply:
    answer: str
    outcome: Outcome = "ANSWERED"
    observed: list[str] = field(default_factory=list)
    inferred: list[str] = field(default_factory=list)
    simulator_only: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    evidence: list[m.Evidence] = field(default_factory=list)
    subjects: list[str] | None = None  # what a follow-up's "it" means; default: the assets asked


@dataclass(frozen=True, slots=True)
class Ask:
    sources: Sources
    run_id: str
    assets: list[str]
    window_s: int | None
    now: Moment  # the run's latest committed step
    snapshot: m.Snapshot | None  # the state at `now`, or the last stored one before it
    graph: GraphState
    live: bool = True  # the run goes on; otherwise "now" is where it ended

    @property
    def now_text(self) -> str:
        return "now" if self.live else "at the end of the run"


# --- Formatting --------------------------------------------------------------------------------


def num(value: float | None, unit: str = "", digits: int = 1) -> str:
    if value is None:
        return "no value"
    text = f"{value:.{digits}f}"
    if "." in text:
        text = text.rstrip("0").rstrip(".") if digits > 1 else text
    if text in ("-0", "-0.0"):
        text = text[1:]
    return f"{text} {unit}".strip() if unit else text


def at(seconds: float) -> str:
    return f"{num(seconds, digits=1).removesuffix('.0')} s"


def joined(items: Sequence[str]) -> str:
    if len(items) <= 1:
        return "".join(items)
    return ", ".join(items[:-1]) + " and " + items[-1]


def rows_of(items: Iterable[Any]) -> list[dict[str, object]]:
    out = []
    for item in items:
        data = item.model_dump(mode="json") if hasattr(item, "model_dump") else dict(item)
        out.append(data)
    return out


def evidence(
    source: Literal["postgresql", "neo4j", "live_state", "configuration"],
    title: str,
    query: str,
    parameters: dict[str, Any],
    rows: list[dict[str, object]],
    moment: Moment | None,
    kind: Literal["template", "generated_cypher", "tool"] = "tool",
) -> m.Evidence:
    return m.Evidence(
        source=source,
        kind=kind,
        title=title,
        query=" ".join(query.split()),
        parameters={k: v for k, v in parameters.items() if k != "limit"},
        rows=rows[:MAX_ROWS_SHOWN],
        row_count=len(rows),
        as_of_sequence=None if moment is None else moment.sequence,
        as_of_time_s=None if moment is None else moment.time_s,
    )


def snapshot_evidence(ask: Ask, rows: list[dict[str, object]], title: str) -> m.Evidence:
    snap = ask.snapshot
    moment = None if snap is None else Moment(snap.sequence, snap.simulated_time_s)
    source: Literal["live_state", "postgresql"] = (
        "live_state"
        if ask.live and snap is not None and snap.sequence == ask.now.sequence
        else "postgresql"
    )
    return evidence(source, title, "committed snapshot", {"run_id": ask.run_id}, rows, moment)


def snapshot_note(ask: Ask) -> list[str]:
    snap = ask.snapshot
    if snap is None or snap.sequence == ask.now.sequence:
        return []
    return [
        f"The machine states are from the last stored snapshot, step {snap.sequence} "
        f"({at(snap.simulated_time_s)}); the run has reached step {ask.now.sequence}."
    ]


async def from_graph[T](
    ask: Ask, reply: Reply, query: Callable[[], Awaitable[T]]
) -> tuple[T, Moment | None] | None:
    """The graph's answer, or None with a note when the graph can't give one."""
    note = ask.graph.note(ask.now)
    if not ask.graph.available:
        reply.notes.append(note or "The knowledge graph is unavailable.")
        return None
    try:
        rows, status = await ask.sources.ask_graph(query())
    except GraphUnavailable as error:
        reply.notes.append(f"The knowledge graph is unavailable: {error}")
        return None
    state = GraphState.of(status, ask.run_id, ask.now.sequence)
    note = state.note(ask.now)
    if note:
        reply.notes.append(note)
    moment = None
    if state.complete_to is not None:
        step_s = ask.sources.config.physics.dt_s
        moment = Moment(state.complete_to, round(state.complete_to * step_s, 6))
    return rows, moment


def machine(ask: Ask, asset_id: str) -> m.Machine | None:
    if ask.snapshot is None:
        return None
    return next((x for x in ask.snapshot.machines if x.asset_id == asset_id), None)


def is_state(state: str) -> str:
    """ "is RUNNING", "is in MAINTENANCE"."""
    return f"is in {state}" if state == OperatingState.MAINTENANCE else f"is {state}"


def no_state(ask: Ask) -> Reply:
    kept = "No state has been stored for this run yet."
    if ask.now.sequence > 0:
        kept = (
            "The machine states of this run are no longer kept: old telemetry is removed. Its "
            "events, commands and work orders are still there."
        )
    return Reply(kept, "UNAVAILABLE")


def state_text(x: m.Machine) -> str:
    parts = [str(x.operating_state)]
    if x.stopped_by_twin:
        parts.append("stopped by the twin")
    if x.derated:
        parts.append(f"derated to {num(x.speed_setpoint_ratio * 100, '%', 0)} speed")
    return ", ".join(parts)


def finding(kind: str, sensors: Sequence[str], value: float, threshold: float, unit: str,
            expected: float | None, measured: float | None = None) -> str:  # fmt: skip
    """What an alert's rule compared, in words. Only a limit alert's value is a measurement."""
    names = joined(sensors)
    match kind:
        case "RESIDUAL":
            actual = "" if measured is None else f"{names} measured {num(measured, unit)}, "
            model = "" if expected is None else f" {num(expected, unit)}"
            return (
                f"{actual or f'{names} was '}{num(value, unit)} above the expected{model}, "
                f"threshold {num(threshold, unit)} above it"
            )
        case "JAM":
            return (
                f"the motor current was {num(value)} times what the twin expects for the belt "
                f"load, limit {num(threshold)} times, while the belt was slow ({names})"
            )
        case "SIGNAL_LOSS":
            return f"{names} had sent no valid reading for {num(value, 's')}, limit {at(threshold)}"
        case _:
            return f"{names} measured {num(value, unit)}, limit {num(threshold, unit)}"


def stored_finding(alert: dict[str, Any]) -> str:
    sensors = alert["sensor_ids"]
    measured = alert["readings"].get(sensors[0]) if sensors else None
    return finding(alert["kind"], sensors, alert["value"], alert["threshold"], alert["unit"],
                   alert.get("expected"), measured)  # fmt: skip


def alert_text(a: m.Alert) -> str:
    detail = finding(a.kind, a.sensor_ids, a.value, a.threshold, a.unit, a.expected)
    head = f"{a.alert_id} {a.severity} ({a.basis.lower()}): {a.message}"
    return f"{head}: {detail}, at {at(a.raised_at_s)}"


def limits_text(ask: Ask, asset_id: str) -> str:
    """The limits that the twin's policy sets for an asset, from the configuration."""
    config = ask.sources.config
    kind = config.asset(asset_id).type
    units = {s.spec.kind: s.spec.unit for s in config.sensors() if s.asset_id == asset_id}
    parts = [
        f"{str(r.kind).replace('_', ' ')} warning {num(r.warning, units.get(r.kind, ''))}, "
        f"critical {num(r.critical, units.get(r.kind, ''))}"
        for r in config.twin.limits.get(kind, [])
    ]
    residual = config.twin.residuals.get(kind)
    if residual is not None:
        parts.append(
            f"{str(residual.kind).replace('_', ' ')} "
            f"{num(residual.threshold, units.get(residual.kind, ''))} above the expected value"
        )
    if kind == "CONVEYOR":
        jam = config.twin.jam
        parts.append(
            f"a jam at {num(jam.current_above_ratio)} times the expected motor current with the "
            f"belt below {num(jam.speed_below_ratio * 100, '%', 0)} of its speed"
        )
    return f"{asset_id}: " + "; ".join(parts)


def limits_evidence(ask: Ask, assets: Sequence[str]) -> m.Evidence:
    rows: list[dict[str, object]] = [{"asset_id": a, "limits": limits_text(ask, a)} for a in assets]
    return evidence("configuration", "Limits", "twin.yaml", {"assets": list(assets)}, rows, None)


@dataclass(frozen=True, slots=True)
class DownPeriod:
    stop: m.CommandState  # the command that stopped the machine
    also: list[m.CommandState]  # stop commands while it was already down
    restarted: m.CommandState | None
    earlier: int  # down periods before this one


def down_period(commands: Sequence[m.CommandState]) -> DownPeriod | None:
    """The latest time that commands stopped the machine. `commands`: newest first."""
    found: DownPeriod | None = None
    down = False
    applied = [c for c in reversed(commands) if c.status == "APPLIED"]
    for c in applied:
        if c.action == "StopAsset" and not down:
            found, down = DownPeriod(c, [], None, 0 if found is None else found.earlier + 1), True
        elif c.action == "StopAsset" and found is not None:
            found.also.append(c)
        elif c.action == "StartAsset" and down and found is not None:
            found, down = replace(found, restarted=c), False
    return found


PROBLEM_STATES = (OperatingState.STOPPED, OperatingState.MAINTENANCE)


# --- Tools -------------------------------------------------------------------------------------


async def machine_status(ask: Ask) -> Reply:
    snap = ask.snapshot
    if snap is None:
        return no_state(ask)
    reply = Reply("", notes=snapshot_note(ask))
    machines = [x for x in snap.machines if not ask.assets or x.asset_id in ask.assets]
    alerts = {a.alert_id: a for a in snap.alerts}
    sensors = [s for s in snap.sensors if any(s.asset_id == x.asset_id for x in machines)]
    reply.evidence.append(
        snapshot_evidence(
            ask,
            [
                {
                    "asset_id": x.asset_id,
                    "operating_state": x.operating_state,
                    "health": x.health,
                    "alert_ids": x.alert_ids,
                    "stopped_by_twin": x.stopped_by_twin,
                    "speed_setpoint_ratio": x.speed_setpoint_ratio,
                    "downtime_s": x.downtime_s,
                }
                for x in machines
            ],
            "Machine states",
        )
    )
    when = f"as of {at(snap.simulated_time_s)} (step {snap.sequence})"
    for x in machines:
        if x.operating_state in PROBLEM_STATES or len(ask.assets) == 1:
            reply.observed.append(f"{x.asset_id} {is_state(x.operating_state)}.")
        if x.health != Health.NORMAL or len(ask.assets) == 1:
            reply.inferred.append(f"The twin rates {x.asset_id}'s health {x.health}.")
        for alert_id in x.alert_ids:
            if alert_id in alerts:
                a = alerts[alert_id]
                (reply.observed if a.basis == "OBSERVED" else reply.inferred).append(alert_text(a))
        for a in (alerts[i] for i in x.alert_ids if i in alerts):
            if a.suspected_cause:
                reply.inferred.append(
                    f"Suspected cause on {x.asset_id}: {a.suspected_cause} "
                    "(a suspicion, not a finding)."
                )
    if len(ask.assets) == 1:
        (x,) = machines
        for s in sensors:
            expected = "" if s.expected is None else f", the twin expects {num(s.expected, s.unit)}"
            reply.observed.append(
                f"{s.sensor_id} "
                + ("sends no reading" if s.value is None else f"reads {num(s.value, s.unit)}")
                + f" ({s.quality}){expected}."
            )
        speed = num(x.speed_setpoint_ratio * 100, "%", 0)
        problems = [alerts[i].message for i in x.alert_ids if i in alerts]
        reply.answer = (
            f"{x.asset_id} is {state_text(x)} with health {x.health} {when}. "
            f"Speed setpoint {speed}, downtime in this run {num(x.downtime_s, 's')}."
            + (f" Active alerts: {joined(problems)}." if problems else " No active alerts.")
        )
        return reply
    problem = [
        x
        for x in machines
        if x.health != Health.NORMAL or x.operating_state in PROBLEM_STATES or x.alert_ids
    ]
    waiting = [
        x.asset_id
        for x in machines
        if x.operating_state in (OperatingState.BLOCKED, OperatingState.STARVED)
    ]
    if not problem:
        reply.answer = (
            f"No machine{f' of {joined(ask.assets)}' if ask.assets else ''} has a problem "
            f"{when}: all {len(machines)} report NORMAL health, "
            "none is stopped and there are no active alerts."
        )
    else:
        reply.subjects = [x.asset_id for x in problem]
        listed = [f"{x.asset_id} ({state_text(x)}, health {x.health})" for x in problem]
        reply.answer = (
            f"{len(problem)} of {len(machines)} machines have problems {when}: {joined(listed)}."
        )
    if waiting:
        reply.observed.append(
            f"Waiting for material or space (BLOCKED or STARVED): {joined(waiting)}."
        )
    return reply


async def abnormal_sensors(ask: Ask) -> Reply:
    reply = Reply("")
    current = {s.sensor_id: s for s in ask.snapshot.sensors} if ask.snapshot else {}
    got = await from_graph(ask, reply, lambda: ask.sources.graph.abnormal_sensors(ask.run_id))
    rows: list[dict[str, Any]]
    if got is None:
        reply.notes.append("Answered from the committed state and the configuration instead.")
        rows = _alerts_without_graph(ask)
        source_moment = (
            None
            if ask.snapshot is None
            else Moment(ask.snapshot.sequence, ask.snapshot.simulated_time_s)
        )
        reply.evidence.append(
            evidence(
                "live_state",
                "Active alerts",
                "committed snapshot",
                {"run_id": ask.run_id},
                rows,
                source_moment,
            )
        )
    else:
        rows, moment = got
        reply.evidence.append(
            evidence(
                "neo4j",
                "Sensors behind active alerts",
                q.ABNORMAL_SENSORS,
                {"run_id": ask.run_id, "limit": q.MAX_ROWS},
                rows,
                moment,
                "template",
            )
        )
        if ask.snapshot is not None:
            reply.notes.append(
                f"Alerts are from the graph; current readings from the committed state at step "
                f"{ask.snapshot.sequence}."
            )
    if ask.assets:
        rows = [r for r in rows if r["asset_id"] in ask.assets]
    reply.subjects = list(dict.fromkeys(r["asset_id"] for r in rows))
    by_sensor: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        by_sensor.setdefault(row["sensor_id"], []).append(row)
    lines = []
    kinds = await _alert_kinds(ask, [r["alert_id"] for r in rows]) if rows else {}
    for sensor_id, alerts in by_sensor.items():
        first = alerts[0]
        unit = first["unit"]
        limits = (
            f"limits: warning {num(first['warning_limit'], unit)}, "
            f"critical {num(first['critical_limit'], unit)}"
            if first["warning_limit"] is not None
            else "no fixed limits"
        )
        now = current.get(sensor_id)
        if now is not None:
            reply.observed.append(
                f"{sensor_id} "
                + ("sends no reading" if now.value is None else f"reads {num(now.value, now.unit)}")
                + f" {ask.now_text} ({now.quality})"
                + (
                    ""
                    if now.expected is None
                    else f"; the twin expects {num(now.expected, now.unit)}"
                )
                + "."
            )
        for a in alerts:
            said = finding(kinds.get(a["alert_id"], "LIMIT"), [sensor_id], a["value"],
                           a["threshold"], a["alert_unit"], None)  # fmt: skip
            line = (
                f"{a['alert_id']} {a['severity']}: {a['message']}: {said}, "
                f"since {at(a['raised_at_s'])}."
            )
            (reply.inferred if a["basis"] == "INFERRED" else reply.observed).append(line)
        who = f", {first['engineer']} responsible" if first.get("engineer") else ""
        severities = sorted({a["severity"] for a in alerts})
        lost = ""
        if any(kinds.get(a["alert_id"]) == "SIGNAL_LOSS" for a in alerts):
            lost = ", its signal is lost"
        lines.append(
            f"{sensor_id} on {first['asset_id']} ({first['area']}{who}): "
            f"{joined(severities)}{lost}; {limits}"
        )
    scope = f" on {joined(ask.assets)}" if ask.assets else ""
    if not lines:
        reply.answer = (
            f"No sensor{scope} is abnormal: there are no active alerts{scope} {ask.now_text}."
        )
        shown = ask.assets or _one_per_type(ask)
        reply.answer += " Limits: " + ". ".join(limits_text(ask, a) for a in shown) + "."
        reply.evidence.append(limits_evidence(ask, shown))
    else:
        count = f"{len(lines)} sensor{'s are' if len(lines) > 1 else ' is'}"
        reply.answer = f"{count} abnormal{scope}: " + "; ".join(lines) + "."
    return reply


async def _alert_kinds(ask: Ask, alert_ids: Sequence[str]) -> dict[str, str]:
    """The kind of each alert: the graph doesn't store it."""
    if ask.snapshot is not None:
        known = {a.alert_id: str(a.kind) for a in ask.snapshot.alerts}
        if set(alert_ids) <= set(known):
            return known
    raised = await ask.sources.history.events(
        ask.run_id, None, event_types=["AlertRaised"], to_s=ask.now.time_s, limit=500
    )
    return {payload(e)["alert"]["alert_id"]: payload(e)["alert"]["kind"] for e in raised.events}


def _one_per_type(ask: Ask) -> list[str]:
    """Limits are set per machine type: one asset shows them for all of its type."""
    first: dict[str, str] = {}
    for asset in ask.sources.config.layout.assets:
        first.setdefault(str(asset.type), asset.id)
    return list(first.values())


def _alerts_without_graph(ask: Ask) -> list[dict[str, Any]]:
    if ask.snapshot is None:
        return []
    config = ask.sources.config
    sensors = {s.id: s for s in config.sensors()}
    limits = {(t, r.kind): r for t, rules in config.twin.limits.items() for r in rules}
    areas = {a.id: a.name for a in config.layout.areas}
    rows = []
    for a in ask.snapshot.alerts:
        for sensor_id in a.sensor_ids:
            spec = sensors[sensor_id]
            asset = config.asset(spec.asset_id)
            limit = limits.get((asset.type, spec.spec.kind))
            engineer = next(
                (e for e in config.layout.engineers if asset.id in e.responsible_for), None
            )
            rows.append(
                {
                    "sensor_id": sensor_id,
                    "kind": str(spec.spec.kind),
                    "unit": spec.spec.unit,
                    "warning_limit": limit.warning if limit else None,
                    "critical_limit": limit.critical if limit else None,
                    "asset_id": asset.id,
                    "area": areas[asset.area],
                    "engineer_id": engineer.id if engineer else None,
                    "engineer": engineer.name if engineer else None,
                    "alert_id": a.alert_id,
                    "severity": str(a.severity),
                    "basis": str(a.basis),
                    "message": a.message,
                    "value": a.value,
                    "threshold": a.threshold,
                    "alert_unit": a.unit,
                    "raised_at_s": a.raised_at_s,
                }
            )
    return rows


async def location(ask: Ask) -> Reply:
    (asset_id,) = ask.assets[:1]
    config = ask.sources.config
    asset = config.asset(asset_id)
    reply = Reply("")
    got = await from_graph(
        ask, reply, lambda: ask.sources.graph.read(LOCATION, asset_id=asset_id, limit=q.MAX_ROWS)
    )
    if got is None:
        reply.notes.append("Answered from the factory configuration instead.")
        area = next(a for a in config.layout.areas if a.id == asset.area)
        rows: list[dict[str, Any]] = [
            {
                "asset_id": asset_id,
                "type": str(asset.type),
                "area_id": area.id,
                "area": area.name,
                "engineer_id": e.id,
                "engineer": e.name,
                "skills": list(e.skills),
            }
            for e in config.layout.engineers
            if asset_id in e.responsible_for
        ]
        reply.evidence.append(
            evidence("configuration", "Layout", "factory.yaml", {"asset_id": asset_id}, rows, None)
        )
    else:
        rows = got[0]
        reply.evidence.append(
            evidence(
                "neo4j",
                "Location and responsibility",
                LOCATION,
                {"asset_id": asset_id, "limit": q.MAX_ROWS},
                rows,
                got[1],
                "template",
            )
        )
    if not rows:
        return Reply(
            f"The graph has no location for {asset_id} yet.", "UNAVAILABLE", notes=reply.notes
        )
    first = rows[0]
    engineers = [r for r in rows if r["engineer_id"]]
    position = asset.position
    reply.evidence.append(
        evidence(
            "configuration",
            "Position",
            "factory.yaml",
            {"asset_id": asset_id},
            [{"asset_id": asset_id, "x_m": position.x, "y_m": position.y}],
            None,
        )
    )
    who = (
        joined(
            [
                f"{r['engineer']} ({r['engineer_id']}; skills: {', '.join(r['skills'])})"
                for r in engineers
            ]
        )
        if engineers
        else "nobody"
    )
    verb = "is" if len(engineers) <= 1 else "are"
    reply.answer = (
        f"{asset_id} is a {first['type']} machine in {first['area']} ({first['area_id']}), at "
        f"x {num(position.x, 'm')}, y {num(position.y, 'm')} on the floor. {who} {verb} "
        f"responsible for it."
    )
    if ask.snapshot is not None:
        for r in engineers:
            e = next((x for x in ask.snapshot.engineers if x.engineer_id == r["engineer_id"]), None)
            if e is not None:
                where = f" at {e.asset_id}" if e.asset_id else ""
                reply.observed.append(
                    f"{e.name} is {e.phase}{where} as of {at(ask.snapshot.simulated_time_s)}."
                )
    return reply


async def downstream(ask: Ask) -> Reply:
    (asset_id,) = ask.assets[:1]
    reply = Reply("")
    got = await from_graph(ask, reply, lambda: ask.sources.graph.downstream(asset_id))
    rows: list[dict[str, Any]]
    if got is None:
        reply.notes.append("Answered from the factory configuration instead.")
        rows = _downstream_from_config(ask, asset_id)
        reply.evidence.append(
            evidence(
                "configuration", "Material flow", "factory.yaml", {"asset_id": asset_id}, rows, None
            )
        )
    else:
        rows = got[0]
        reply.evidence.append(
            evidence(
                "neo4j",
                "Downstream assets",
                q.DOWNSTREAM,
                {"asset_id": asset_id, "limit": q.MAX_ROWS},
                rows,
                got[1],
                "template",
            )
        )
    if not rows:
        reply.answer = f"No asset depends on {asset_id} along the material flow."
        return reply
    listed = [
        f"{r['asset_id']} ({r['area']}, {r['distance']} "
        f"step{'s' if r['distance'] > 1 else ''} away)"
        for r in rows
    ]
    reply.answer = (
        f"{len(rows)} asset{'s depend' if len(rows) > 1 else ' depends'} on {asset_id} along the "
        f"material flow: {joined(listed)}."
    )
    for r in rows:
        x = machine(ask, r["asset_id"])
        if x is not None:
            reply.observed.append(f"{x.asset_id} {is_state(x.operating_state)} {ask.now_text}.")
    return reply


def _downstream_from_config(ask: Ask, asset_id: str) -> list[dict[str, Any]]:
    config = ask.sources.config
    feeds: dict[str, list[str]] = {}
    for edge in topology(config)["feeds"]:
        feeds.setdefault(edge["source"], []).append(edge["target"])
    areas = {a.id: a.name for a in config.layout.areas}
    distance, queue = {asset_id: 0}, deque([asset_id])
    while queue:
        current = queue.popleft()
        for target in feeds.get(current, []):
            if target not in distance and distance[current] < 10:
                distance[target] = distance[current] + 1
                queue.append(target)
    return sorted(
        (
            {
                "asset_id": a,
                "type": str(config.asset(a).type),
                "area": areas[config.asset(a).area],
                "distance": d,
            }
            for a, d in distance.items()
            if a != asset_id
        ),
        key=lambda r: (r["distance"], r["asset_id"]),
    )


async def _all_orders(ask: Ask) -> Reply:
    orders = await ask.sources.history.work_orders(ask.run_id, limit=MAX_ROWS_SHOWN)
    names = {e.id: e.name for e in ask.sources.config.layout.engineers}
    reply = Reply("", subjects=[])
    reply.evidence.append(
        evidence(
            "postgresql",
            "Work orders",
            "work_orders(run_id)",
            {"run_id": ask.run_id},
            rows_of(orders),
            ask.now,
        )
    )
    still_open = [o for o in orders if o.status not in CLOSED_STATUSES]
    reply.subjects = list(dict.fromkeys(o.asset_id for o in still_open))
    listed = [
        f"{o.work_order_id} for {o.asset_id} ({o.priority}, {o.status}, "
        f"{names.get(o.engineer_id, o.engineer_id) if o.engineer_id else 'nobody assigned'})"
        for o in still_open
    ]
    count = f"{len(listed)} work order{' is' if len(listed) == 1 else 's are'} open"
    closed = len(orders) - len(still_open)
    reply.answer = (
        f"{count}: {joined(listed)}." if listed else "No work order is open."
    ) + f" {closed} {'is' if closed == 1 else 'are'} closed in this run."
    return reply


async def repair(ask: Ask) -> Reply:
    if not ask.assets:
        return await _all_orders(ask)
    (asset_id,) = ask.assets[:1]
    history = ask.sources.history
    orders = await history.work_orders(ask.run_id, asset_id, limit=20)
    stops = await history.commands(
        ask.run_id, asset_id, actions=["StopAsset", "StartAsset"], to_s=ask.now.time_s, limit=200
    )
    reply = Reply("", notes=snapshot_note(ask))
    moment = ask.now
    reply.evidence.append(
        evidence(
            "postgresql",
            "Work orders",
            "work_orders(run_id, asset_id)",
            {"run_id": ask.run_id, "asset_id": asset_id},
            rows_of(orders),
            moment,
        )
    )
    reply.evidence.append(
        evidence(
            "postgresql",
            "Stop and start commands",
            "commands(run_id, asset_id, action in StopAsset, StartAsset)",
            {"run_id": ask.run_id, "asset_id": asset_id},
            rows_of(stops),
            moment,
        )
    )
    names = {e.id: e.name for e in ask.sources.config.layout.engineers}
    open_orders = [o for o in orders if o.status not in CLOSED_STATUSES]
    sentences = []
    if open_orders:
        o = open_orders[0]
        if o.engineer_id:
            sentences.append(
                f"{names.get(o.engineer_id, o.engineer_id)} ({o.engineer_id}) is on {asset_id} "
                f"under "
                f"work order {o.work_order_id} ({o.priority}), status {o.status} since "
                f"{at(o.updated_at_s)}."
            )
        else:
            sentences.append(
                f"Work order {o.work_order_id} ({o.priority}) for {asset_id} is {o.status}: no "
                "engineer is assigned yet."
            )
        if o.suspected_cause:
            reply.inferred.append(f"{o.work_order_id}: the twin suspects {o.suspected_cause}.")
        if o.confirmed_causes:
            reply.observed.append(
                f"{o.work_order_id}: the inspection confirmed "
                f"{joined([str(c) for c in o.confirmed_causes])}."
            )
        reply.inferred.append(f"{o.work_order_id} was created at {at(o.created_at_s)}: {o.reason}.")
    else:
        sentences.append(f"No work order for {asset_id} is open.")
        if orders:
            o = orders[0]
            who = f" by {names.get(o.engineer_id, o.engineer_id)}" if o.engineer_id else ""
            sentences.append(
                f"The last one, {o.work_order_id}, was {o.status}{who} at {at(o.updated_at_s)}."
            )
    x = machine(ask, asset_id)
    if x is not None:
        down = x.operating_state in PROBLEM_STATES
        period = down_period(stops)
        repeated = period is not None and period.earlier > 0
        if down and period is not None:
            since = period.stop.decided_at_s or 0.0
            # The counter is exact, but only as recent as the snapshot, and it adds up all stops.
            old = ask.snapshot is None or ask.snapshot.sequence != ask.now.sequence
            lasted = ask.now.time_s - since if old or repeated else x.downtime_s
            sentences.append(
                f"{asset_id} {'has been' if ask.live else 'was'} down ({x.operating_state}) since "
                f"{at(since)}: {num(lasted, 's')} as of {at(ask.now.time_s)}."
            )
        else:
            sentences.append(f"{asset_id} {is_state(x.operating_state)} {ask.now_text}.")
            if period is not None and period.restarted is not None:
                sentences.append(
                    f"It was last down from {at(period.stop.decided_at_s or 0.0)} to "
                    f"{at(period.restarted.decided_at_s or 0.0)}."
                )
        if not down or period is None or repeated:
            sentences.append(f"Its downtime in this run is {num(x.downtime_s, 's')}.")
        reply.observed.append(
            f"{asset_id} {is_state(x.operating_state)}; downtime {num(x.downtime_s, 's')}."
        )
        reply.evidence.append(
            snapshot_evidence(
                ask,
                [
                    {
                        "asset_id": x.asset_id,
                        "operating_state": x.operating_state,
                        "downtime_s": x.downtime_s,
                    }
                ],
                "Machine state",
            )
        )
        if ask.snapshot is not None:
            for e in ask.snapshot.engineers:
                if e.asset_id == asset_id:
                    reply.observed.append(
                        f"{e.name} is {e.phase} at {asset_id} since {at(e.phase_started_at_s)}."
                    )
    reply.answer = " ".join(sentences)
    return reply


async def telemetry_trend(ask: Ask) -> Reply:
    (asset_id,) = ask.assets[:1]
    window = ask.window_s or 300
    start = max(0.0, ask.now.time_s - window)
    sensors = [s for s in ask.sources.config.sensors() if s.asset_id == asset_id]
    reply = Reply("")
    lines = []
    for s in sensors:
        series = await ask.sources.history.readings(
            ask.run_id, s.id, s.spec.unit, from_s=start, to_s=ask.now.time_s, max_points=20
        )
        points = [p for p in series.points if p.mean is not None]
        gap = _gap(series, ask.now.time_s, ask.sources.config.physics.dt_s)
        reply.evidence.append(
            evidence(
                "postgresql",
                f"Readings of {s.id}",
                "readings(run_id, sensor_id, from_s, to_s)",
                {"run_id": ask.run_id, "sensor_id": s.id, "from_s": start, "to_s": ask.now.time_s},
                rows_of(series.points),
                Moment(series.as_of_sequence, ask.now.time_s),
            )
        )
        if not points:
            why = " (old readings are removed)" if not series.points and ask.now.sequence else ""
            lines.append(f"{s.id} has no readings in this window{why}")
            continue
        first, last = points[0], points[-1]
        low = min(p.minimum for p in points if p.minimum is not None)
        high = max(p.maximum for p in points if p.maximum is not None)
        unit = s.spec.unit
        change = (last.mean or 0.0) - (first.mean or 0.0)
        spread = max(abs(first.mean or 0.0) * 0.03, 0.05)
        direction = "rose" if change > spread else "fell" if change < -spread else "stayed steady"
        if direction == "stayed steady":
            text = f"{s.id} stayed near {num(last.mean, unit)}"
        else:
            text = f"{s.id} {direction} from {num(first.mean, unit)} to {num(last.mean, unit)}"
        ends = [v for v in (first.mean, last.mean) if v is not None]
        if ends and high > max(ends) + 4 * spread:
            peak = max(points, key=lambda p: p.maximum if p.maximum is not None else -1e300)
            text += f", peaking at {num(high, unit)} around {at(peak.to_s)}"
        elif ends and low < min(ends) - 4 * spread:
            trough = min(points, key=lambda p: p.minimum if p.minimum is not None else 1e300)
            text += f", dipping to {num(low, unit)} around {at(trough.to_s)}"
        lines.append(f"{text} (min {num(low, unit)}, max {num(high, unit)}){gap}")
        reply.observed.append(f"{text}, between {at(first.from_s)} and {at(last.to_s)}{gap}.")
        if last.expected_mean is not None:
            reply.inferred.append(
                f"The twin expected {s.id} near {num(last.expected_mean, unit)} at the end of "
                "the window."
            )
    reply.answer = (
        f"{asset_id} from {at(start)} to {at(ask.now.time_s)}: " + "; ".join(lines) + "."
        if lines
        else f"{asset_id} has no sensors."
    )
    return reply


def _gap(series: m.ReadingHistory, now_s: float, step_s: float) -> str:
    """Says when samples are missing: a trend across a gap looks complete otherwise."""
    if not series.points:
        return ""
    missing = [p for p in series.points if p.samples == 0]
    steps = sum(round((p.to_s - p.from_s) / step_s) + 1 for p in series.points)
    lost = steps - sum(p.samples for p in series.points)
    if not missing:
        return f"; {lost} of {steps} samples are missing" if lost > 0.02 * steps else ""
    gaps: list[tuple[float, float]] = []
    for before, p in zip([None, *series.points], series.points, strict=False):
        if p.samples:
            continue
        if before is not None and not before.samples:
            gaps[-1] = (gaps[-1][0], p.to_s)
        else:
            gaps.append((p.from_s, p.to_s))
    texts = [
        f"from about {at(start)} "
        + ("up to the latest step" if end >= now_s - step_s else f"to {at(end)}")
        for start, end in gaps
    ]
    return f"; NO SIGNAL {joined(texts)}, {lost} of {steps} samples are missing"


async def first_suspicion(ask: Ask) -> Reply:
    (asset_id,) = ask.assets[:1]
    history = ask.sources.history
    raised = await history.events(
        ask.run_id, asset_id, event_types=["AlertRaised"], to_s=ask.now.time_s, limit=200
    )
    reply = Reply("")
    alerts = sorted(raised.events, key=lambda e: (e.sequence, e.index))
    moment = Moment(raised.as_of_sequence, ask.now.time_s)
    if not alerts:
        reply.evidence.append(
            evidence(
                "postgresql",
                "Alerts raised",
                "events(run_id, asset_id, AlertRaised)",
                {"run_id": ask.run_id, "asset_id": asset_id},
                [],
                moment,
            )
        )
        reply.answer = (
            f"The twin hasn't suspected a problem with {asset_id} in this run, up to "
            f"{at(ask.now.time_s)} (step {ask.now.sequence})."
        )
        return reply
    episode = alerts[0].correlation_id
    in_episode = [e for e in alerts if e.correlation_id == episode]
    first = in_episode[0]
    rules = await history.events(
        ask.run_id, asset_id, event_types=["RuleEvaluated"], correlation_id=episode, limit=200
    )
    reply.evidence.append(
        evidence(
            "postgresql",
            "Alerts raised",
            "events(run_id, asset_id, AlertRaised)",
            {"run_id": ask.run_id, "asset_id": asset_id},
            [_event_row(e) for e in in_episode],
            moment,
        )
    )
    alert: dict[str, Any] = payload(first)["alert"]
    rule = next(
        (
            payload(e)
            for e in rules.events
            if e.sequence == first.sequence and payload(e).get("rule_id") == alert["rule_id"]
        ),
        None,
    )
    reply.evidence.append(
        evidence(
            "postgresql",
            "Rule evaluations",
            "events(run_id, asset_id, RuleEvaluated, episode)",
            {"run_id": ask.run_id, "asset_id": asset_id, "correlation_id": episode},
            [_event_row(e) for e in sorted(rules.events, key=lambda e: e.sequence)],
            moment,
        )
    )
    unit = alert["unit"]
    sensor = alert["sensor_ids"][0] if alert["sensor_ids"] else None
    measured = alert["readings"].get(sensor) if sensor else None
    held = f" for {num(rule['held_s'], 's')}" if rule and rule["held_s"] else ""
    expected = alert.get("expected")
    sentences = [
        f"The twin first suspected a problem with {asset_id} at {at(first.simulated_time_s)} "
        f'(step {first.sequence}): {alert["alert_id"]} "{alert["message"]}", '
        f"{alert['severity']}, {str(alert['basis']).lower()}."
    ]
    if expected is not None and measured is not None:
        more = measured - expected
        sentences.append(
            f"It expected {num(expected, unit)} and {sensor} measured {num(measured, unit)}, "
            f"{num(abs(more), unit)} {'more' if more >= 0 else 'less'} than expected."
        )
        reply.inferred.append(f"Expected {sensor}: {num(expected, unit)} (the twin's model).")
    else:
        sentences.append(f"The rule found that {stored_finding(alert)}.")
        measured = measured if alert["kind"] == "LIMIT" else None
    if measured is not None:
        reply.observed.append(
            f"{sensor} measured {num(measured, unit)} at {at(first.simulated_time_s)}."
        )
    reply.inferred.append(f"Rule {alert['rule_id']} triggered{held}: {stored_finding(alert)}.")
    if alert.get("suspected"):
        reply.inferred.append(
            f"Suspected cause: {alert['suspected']} (a suspicion, not a finding)."
        )
    later = [payload(e)["alert"] for e in in_episode[1:]]
    if later:
        steps = [f"{a['severity']} at {at(a['raised_at'])} ({a['message']})" for a in later]
        sentences.append(f"Later in the same episode: {joined(steps)}.")
    others = list(dict.fromkeys(e.correlation_id for e in alerts if e.correlation_id != episode))
    if others:
        latest = next(e for e in alerts if e.correlation_id == others[-1])
        sentences.append(
            f"There {'was' if len(others) == 1 else 'were'} {len(others)} later "
            f"episode{'' if len(others) == 1 else 's'}, the latest from "
            f'{at(latest.simulated_time_s)}: "{payload(latest)["alert"]["message"]}".'
        )
    reply.answer = " ".join(sentences)
    return reply


async def event_timeline(ask: Ask) -> Reply:
    (asset_id,) = ask.assets[:1]
    window = ask.window_s or 300
    start = max(0.0, ask.now.time_s - window)
    history = ask.sources.history
    found = await history.events(ask.run_id, asset_id, from_s=start, to_s=ask.now.time_s, limit=200)
    commands = await history.commands(
        ask.run_id, asset_id, origins=["OPERATOR", "DEMO"], to_s=ask.now.time_s
    )
    commands = [c for c in commands if (c.decided_at_s or 0.0) > start]
    events = sorted(found.events, key=lambda e: (e.sequence, e.index))
    moment = Moment(found.as_of_sequence, ask.now.time_s)
    reply = Reply("")
    reply.evidence.append(
        evidence(
            "postgresql",
            "Events",
            "events(run_id, asset_id, from_s, to_s)",
            {"run_id": ask.run_id, "asset_id": asset_id, "from_s": start, "to_s": ask.now.time_s},
            [_event_row(e) for e in events],
            moment,
        )
    )
    reply.evidence.append(
        evidence(
            "postgresql",
            "Operator and demo commands",
            "commands(run_id, asset_id, origin in OPERATOR, DEMO)",
            {"run_id": ask.run_id, "asset_id": asset_id},
            rows_of(commands),
            moment,
        )
    )
    if found.more:
        reply.notes.append(f"There were more than {len(events)} events: the oldest are left out.")
    for e in events:
        line = f"{at(e.simulated_time_s)}: {e.summary}"
        if e.event_type == "MaintenanceProgress":
            reply.observed.append(f"{line} (engineer's report)")
        elif e.event_type == "AlertRaised" and payload(e)["alert"]["basis"] == "OBSERVED":
            lost = payload(e)["alert"]["kind"] == "SIGNAL_LOSS"
            why = "the sensor stopped sending" if lost else "measured values over a limit"
            reply.observed.append(f"{line} ({why})")
        elif e.event_type != "RestartEvaluated":
            reply.inferred.append(line)
    for c in sorted(commands, key=lambda c: c.decided_sequence or 0):
        text = f"{at(c.decided_at_s or 0.0)}: {c.action} {c.parameters} {c.status}"
        if c.origin == "DEMO":
            reply.simulator_only.append(f"{text}: a demo control that the twin isn't told about.")
        else:
            reply.observed.append(f"{text}: an operator's command.")
    restarts = sum(1 for e in events if e.event_type == "RestartEvaluated")
    if restarts:
        reply.notes.append(
            f"{restarts} restart checks are left out of the lists; the evidence has them."
        )
    key = [
        f"{at(e.simulated_time_s)} {e.summary}"
        for e in events
        if e.event_type
        in (
            "AlertRaised",
            "AlertCleared",
            "ControlDecision",
            "EpisodeClosed",
            "MaintenanceProgress",
        )
        or (e.event_type == "WorkOrderChanged" and "created" in e.summary)
    ]
    if not events and not commands:
        x = machine(ask, asset_id)
        state = f" It {is_state(x.operating_state)} {ask.now_text}." if x else ""
        span = f"between {at(start)} and {at(ask.now.time_s)}"
        reply.answer = f"Nothing was recorded at {asset_id} {span}.{state}"
        return reply
    shown = key[:MAX_LINES]
    more = f" and {len(key) - MAX_LINES} more" if len(key) > MAX_LINES else ""
    reply.answer = (
        f"{len(events)} events at {asset_id} between {at(start)} and {at(ask.now.time_s)}"
        + (f". The main ones: {'; '.join(shown)}{more}." if shown else ".")
    )
    return reply


async def explain_stop(ask: Ask) -> Reply:
    (asset_id,) = ask.assets[:1]
    history = ask.sources.history
    stops = await history.commands(
        ask.run_id, asset_id, actions=["StopAsset", "StartAsset"], to_s=ask.now.time_s, limit=200
    )
    period = down_period(stops)
    reply = Reply("")
    moment = ask.now
    reply.evidence.append(
        evidence(
            "postgresql",
            "Stop and start commands",
            "commands(run_id, asset_id, action in StopAsset, StartAsset)",
            {"run_id": ask.run_id, "asset_id": asset_id},
            rows_of(stops),
            moment,
        )
    )
    x = machine(ask, asset_id)
    now = f" It {is_state(x.operating_state)} {ask.now_text}." if x else ""
    if period is None:
        reply.answer = (
            f"{asset_id} hasn't been stopped by a command in this run, up to {at(ask.now.time_s)} "
            f"(step {ask.now.sequence}).{now}"
        )
        return reply
    stop = period.stop
    if period.also:
        later = [f"{c.command_id} at {at(c.decided_at_s or 0.0)}" for c in period.also[:5]]
        now = f" Later stop commands, {joined(later)}, found it already down.{now}"
    if period.restarted is not None:
        now = f" It was restarted at {at(period.restarted.decided_at_s or 0.0)}.{now}"
    if period.earlier:
        times = "time" if period.earlier == 1 else "times"
        now += f" It had been stopped {period.earlier} {times} before in this run."
    when = f"{at(stop.decided_at_s or 0.0)} (step {stop.decided_sequence})"
    if stop.origin != "TWIN":
        reply.observed.append(
            f"{stop.origin} command {stop.command_id} stopped {asset_id} at {when}."
        )
        reply.answer = (
            f"{asset_id} was stopped by an {stop.origin.lower()} command at {when}. No rule "
            f"evaluation was involved.{now}"
        )
        return reply
    decided = await history.events(
        ask.run_id,
        asset_id,
        event_types=["ControlDecision", "AlertRaised", "RuleEvaluated"],
        to_s=stop.decided_at_s,
        limit=200,
    )
    events = sorted(decided.events, key=lambda e: (e.sequence, e.index))
    reply.evidence.append(
        evidence(
            "postgresql",
            "Recorded rule evaluations, alerts and decisions",
            "events(run_id, asset_id, ControlDecision, AlertRaised, RuleEvaluated)",
            {"run_id": ask.run_id, "asset_id": asset_id, "to_s": stop.decided_at_s},
            [_event_row(e) for e in events],
            Moment(decided.as_of_sequence, ask.now.time_s),
        )
    )
    decision = next(
        (
            e
            for e in events
            if e.event_type == "ControlDecision" and payload(e).get("command_id") == stop.command_id
        ),
        None,
    )
    alert_id = None if decision is None else payload(decision).get("alert_id")
    raised = next(
        (
            e
            for e in events
            if e.event_type == "AlertRaised" and payload(e)["alert"]["alert_id"] == alert_id
        ),
        None,
    )
    sentences = [f"The twin stopped {asset_id} at {when} with command {stop.command_id}."]
    if decision is not None:
        sentences[0] = sentences[0][:-1] + f': "{payload(decision).get("reason")}".'
    if raised is not None and decision is not None:
        alert: dict[str, Any] = payload(raised)["alert"]
        rule = next(
            (
                payload(e)
                for e in events
                if e.event_type == "RuleEvaluated"
                and e.sequence == raised.sequence
                and payload(e).get("rule_id") == alert["rule_id"]
            ),
            None,
        )
        held = f" for {num(rule['held_s'], 's')}" if rule and rule["held_s"] else ""
        found = stored_finding(alert)
        sentences.append(
            f"Rule {alert['rule_id']} had triggered at {at(raised.simulated_time_s)}{held}: "
            f"{found}, which raised {alert['alert_id']} "
            f"({alert['severity']}, {str(alert['basis']).lower()})."
        )
        if alert["basis"] == "OBSERVED":
            reply.observed.append(f"At {at(raised.simulated_time_s)} {found}.")
        reply.inferred.append(
            f"Rule {alert['rule_id']} triggered{held} and raised {alert['alert_id']}."
        )
        reply.inferred.append(_why_stopped(str(payload(decision).get("reason")), alert))
    episode = None if decision is None else decision.correlation_id
    before = [
        e
        for e in events
        if e.event_type == "AlertRaised"
        and e.correlation_id == episode
        and (raised is None or e.sequence < raised.sequence)
    ]
    if before:
        steps = [
            f"{payload(e)['alert']['severity']} {payload(e)['alert']['alert_id']} at "
            f"{at(e.simulated_time_s)}"
            for e in before
        ]
        sentences.append(f"Earlier alerts of the same episode: {joined(steps)}.")
    reactions = [
        f"{payload(e)['action']} {num(payload(e)['value'], digits=2)} at {at(e.simulated_time_s)}"
        for e in events
        if e.event_type == "ControlDecision"
        and e.correlation_id == episode
        and payload(e).get("command_id") != stop.command_id
        and payload(e).get("value") is not None
    ]
    if reactions:
        sentences.append(f"Before the stop the twin had tried {joined(reactions)}.")
    got = await from_graph(
        ask, reply, lambda: ask.sources.graph.why(ask.run_id, asset_id, "StopAsset", 5)
    )
    if got is not None:
        rows, graph_moment = got
        reply.evidence.append(
            evidence(
                "neo4j",
                "The causal chain",
                q.WHY,
                {"run_id": ask.run_id, "asset_id": asset_id, "action": "StopAsset", "limit": 5},
                rows,
                graph_moment,
                "template",
            )
        )
        row = next((r for r in rows if r["command_id"] == stop.command_id), None)
        if row is not None:
            if row["suspected_causes"]:
                reply.inferred.append(
                    f"The twin suspects {joined(row['suspected_causes'])} "
                    "(a suspicion, not a finding)."
                )
            if row["work_order_ids"]:
                sentences.append(f"Work order {joined(row['work_order_ids'])} addresses the alert.")
            if row["confirmed_causes"]:
                reply.observed.append(
                    f"The inspection confirmed {joined(row['confirmed_causes'])}."
                )
                sentences.append(f"The inspection confirmed {joined(row['confirmed_causes'])}.")
        elif graph_moment is not None:
            reply.notes.append("The graph doesn't have this stop yet.")
        if graph_moment is not None and graph_moment.sequence != ask.now.sequence:
            reply.notes.append(
                f"PostgreSQL is at step {ask.now.sequence}; the graph at step "
                f"{graph_moment.sequence}."
            )
    reply.answer = " ".join(sentences) + now
    return reply


def _why_stopped(reason: str, alert: dict[str, Any]) -> str:
    """Which part of the twin's policy led from the alert to the stop."""
    if reason.startswith("planned stop"):
        return f"This was a {reason}: the alert alone doesn't stop the machine."
    if alert["kind"] == "SIGNAL_LOSS":
        return "The twin's policy stops a machine whose sensor stays silent for too long."
    if alert["severity"] == "CRITICAL":
        return "The twin's policy stops a machine at a CRITICAL alert."
    return f"The twin gave this reason: {reason}."


def payload(e: m.Event) -> dict[str, Any]:
    return e.payload


def _event_row(e: m.Event) -> dict[str, object]:
    return {
        "sequence": e.sequence,
        "simulated_time_s": e.simulated_time_s,
        "event_type": e.event_type,
        "correlation_id": e.correlation_id,
        "summary": e.summary,
    }


TOOLS: dict[Intent, Callable[[Ask], Awaitable[Reply]]] = {
    Intent.MACHINE_STATUS: machine_status,
    Intent.ABNORMAL_SENSORS: abnormal_sensors,
    Intent.LOCATION: location,
    Intent.DOWNSTREAM: downstream,
    Intent.REPAIR: repair,
    Intent.TELEMETRY_TREND: telemetry_trend,
    Intent.FIRST_SUSPICION: first_suspicion,
    Intent.EVENT_TIMELINE: event_timeline,
    Intent.EXPLAIN_STOP: explain_stop,
}
