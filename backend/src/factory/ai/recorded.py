"""What a run has recorded about the machines of a question whose query found nothing.

A query finds nothing when the thing never happened, and also when the model filtered wrongly.
The server can't tell which, so it doesn't claim either: it adds the stored state, stops, alarms
and jobs, from which the user can. No model is asked, and the text goes to the user only.
"""

from collections.abc import Sequence
from typing import Any

from factory.contract import models as m
from factory.domain.events import CLOSED_STATUSES

from .tools import (
    PROBLEM_STATES,
    Ask,
    Reply,
    at,
    evidence,
    is_state,
    joined,
    machine,
    num,
    payload,
    snapshot_evidence,
)

MAX_LISTED = 4
MAX_READ = 200


def mostly_empty(rows: Sequence[dict[str, Any]], assets: Sequence[str]) -> bool:
    """At least half of the columns have no value in any row. A column that only repeats the
    asked machine doesn't count: OPTIONAL MATCH returns it whether or not anything happened."""
    columns = [k for k in (rows[0] if rows else {}) if any(r[k] not in assets for r in rows)]
    empty = [k for k in columns if all(r[k] is None for r in rows)]
    return bool(empty) and 2 * len(empty) >= len(columns)


async def recorded(ask: Ask) -> Reply:
    """One or two sentences per kind of record, for the assets in `ask` or for the whole run."""
    reply = Reply("")
    about: list[str | None] = [*ask.assets] or [None]
    texts = [await _facts(ask, asset, reply) for asset in about]
    # The scope is said: "no alarm" for one machine isn't "no alarm" in the run.
    scopes = ["the whole run" if asset is None else asset for asset in about]
    reply.answer = " ".join(
        f"Recorded for {scope}: {text}" for scope, text in zip(scopes, texts, strict=True)
    )
    return reply


async def _facts(ask: Ask, asset: str | None, reply: Reply) -> str:
    history = ask.sources.history
    alarms = await history.events(
        ask.run_id, asset, event_types=["AlertRaised", "AlertCleared"], limit=MAX_READ
    )
    orders = await history.work_orders(ask.run_id, asset, limit=MAX_READ)
    commands = await history.commands(
        ask.run_id, asset, actions=["StopAsset", "StartAsset"], to_s=ask.now.time_s, limit=MAX_READ
    )
    raised = [payload(e)["alert"] for e in alarms.events if e.event_type == "AlertRaised"]
    cleared = {
        payload(e)["alert_id"]: e.simulated_time_s
        for e in alarms.events
        if e.event_type == "AlertCleared"
    }
    names = {e.id: e.name for e in ask.sources.config.layout.engineers}
    applied = [c for c in reversed(commands) if c.status == "APPLIED"]
    parts = [
        _state(ask, asset, reply),
        _listed("stop or start command", [_command(c, asset) for c in applied]),
        _listed("alarm", [_alarm(a, cleared, asset) for a in reversed(raised)], alarms.more),
        _listed("work order", [_order(o, names, asset) for o in orders]),
    ]
    row: dict[str, object] = {
        "asset_id": asset,
        "stop_and_start_commands": len(applied),
        "alarms": len(raised),
        "work_orders": len(orders),
    }
    about = "the run" if asset is None else asset
    query = "commands, events and work_orders (run_id, asset_id)"
    parameters = {"run_id": ask.run_id, "asset_id": asset}
    reply.evidence.append(
        evidence("postgresql", f"Recorded about {about}", query, parameters, [row], ask.now)
    )
    return " ".join(p for p in parts if p)


def _state(ask: Ask, asset: str | None, reply: Reply) -> str:
    if ask.snapshot is None:
        return ""
    when = at(ask.snapshot.simulated_time_s)
    if asset is None:
        down = [
            f"{x.asset_id} ({x.operating_state})"
            for x in ask.snapshot.machines
            if x.operating_state in PROBLEM_STATES
        ]
        return f"At {when} {joined(down) if down else 'no machine'} {_be(down)} down."
    x = machine(ask, asset)
    if x is None:
        return ""
    state: dict[str, object] = {
        "asset_id": asset,
        "operating_state": x.operating_state,
        "health": x.health,
        "downtime_s": x.downtime_s,
    }
    reply.evidence.append(snapshot_evidence(ask, [state], "Machine state"))
    return (
        f"At {when} {asset} {is_state(x.operating_state)}, the twin rates its health {x.health}, "
        f"and its downtime so far is {num(x.downtime_s, 's')}."
    )


def _be(items: Sequence[str]) -> str:
    return "are" if len(items) > 1 else "is"


def _listed(kind: str, items: Sequence[str], more: bool = False) -> str:
    """ "No alarm." or "2 alarms: ...". `more`: older ones weren't read."""
    if not items:
        return f"No {kind}."
    count = f"{'At least ' if more else ''}{len(items)} {kind}{'s' if len(items) > 1 else ''}"
    left = len(items) - MAX_LISTED
    rest = f"; and {left} more" if left > 0 else ""
    return f"{count}: {'; '.join(items[:MAX_LISTED])}{rest}."


def _on(record_asset: object, asset: str | None) -> str:
    """The machine of a record, unless the sentence is already about that machine."""
    return f" on {record_asset}" if asset is None else ""


def _command(c: m.CommandState, asset: str | None) -> str:
    did = "stopped" if c.action == "StopAsset" else "started"
    who = "the twin" if c.origin == "TWIN" else f"an {c.origin.lower()}"
    which = f" {c.asset_id}" if asset is None else ""
    why = f" ({c.reason})" if c.reason else ""
    return f"{did}{which} by {who} at {at(c.decided_at_s or 0.0)}{why}"


def _alarm(alert: dict[str, Any], cleared: dict[str, float], asset: str | None) -> str:
    end = cleared.get(alert["alert_id"])
    until = "still active" if end is None else f"cleared at {at(end)}"
    return (
        f"{alert['alert_id']} {alert['severity']}{_on(alert['asset_id'], asset)}, "
        f"{alert['message']}, raised at {at(alert['raised_at'])}, {until}"
    )


def _order(o: m.WorkOrder, names: dict[str, str], asset: str | None) -> str:
    who = names.get(o.engineer_id, o.engineer_id) if o.engineer_id else "nobody assigned"
    done = "closed" if o.status in CLOSED_STATUSES else "not finished"
    return (
        f"{o.work_order_id}{_on(o.asset_id, asset)}, {o.status} since {at(o.updated_at_s)} "
        f"({done}), {who}, opened at {at(o.created_at_s)}"
    )
