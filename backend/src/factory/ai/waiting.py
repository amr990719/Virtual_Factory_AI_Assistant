"""Why a healthy machine waits: the neighbour in the line that is down.

A machine without parts (STARVED) or without room for them (BLOCKED) has no stop command, no alarm
and no work order of its own, so everything that is recorded about it says "nothing wrong". The
cause is a machine before or after it. The material flow comes from the configuration, the states
and commands from PostgreSQL. No model is asked, and the text goes to the user only.
"""

import re
from collections.abc import Iterable, Mapping, Sequence

from factory.contract import models as m
from factory.domain.config import FactoryConfig
from factory.domain.enums import OperatingState
from factory.graph.schema import topology

from .guard import normalise
from .router import other_window, window
from .tools import (
    PROBLEM_STATES,
    Ask,
    Reply,
    at,
    down_period,
    evidence,
    is_state,
    joined,
    payload,
)

WAITING = frozenset({str(OperatingState.STARVED), str(OperatingState.BLOCKED)})
DOWN = frozenset(str(s) for s in PROBLEM_STATES)
MAX_READ = 200

_CAUSE = re.compile(
    r"\b(?:why|how come|reasons?|causes?|caused|causing|blame|culprits?|behind|faults?|problems?|"
    r"keeps?|keeping|kept|made|makes?|fix(?:ed)?|holds?|holding|held|prevent\w*|stop(?:s|ping)|"
    r"where (?:does|did|is|sits?) the|who or what)\b"
)
_STANDSTILL = re.compile(
    r"\b(?:wait(?:s|ing|ed)?|starv\w*|block(?:s|ed|ing)?|idle|idling|stuck|stand(?:s|ing)?|stood|"
    r"standstill|held up|hold(?:s|ing)? up|(?:doing|does|did|do) nothing|nothing to do|"
    r"(?:not|no|isn't|aren't|wasn't|weren't|don't|doesn't|didn't|none|can(?:'t|not)|from|again) "
    r"(?:\w+ ){0,5}?(?:work(?:ing)?|mov(?:e|ing)|run(?:ning)?|produc(?:e|ing)|do(?:ing)? anything|"
    r"parts?))\b"
)
_NUMBER = r"(\d+(?:\.\d+)?)"
_AT = r"(?:at|around|about|near|by|circa|roughly|approximately)"
# "Up to second 600" and "after second 500" are periods.
_NOT_A_PERIOD = r"(?<!to )(?<!until )(?<!till )(?<!before )(?<!after )(?<!since )(?<!from )"
_SECOND = re.compile(
    rf"\b{_NOT_A_PERIOD}(?:second|sec\.?|t) ?=? ?{_NUMBER}\b(?! ?(?:%|percent|minutes?|min))"
    rf"|\b{_AT} (?:the )?{_NUMBER} ?(?:s|secs?|seconds?)\b"
)
_MINUTE = re.compile(rf"\b{_NOT_A_PERIOD}minute {_NUMBER}\b|\b{_AT} {_NUMBER} ?(?:minutes?|min)\b")
_PERIOD = re.compile(
    rf"\b(?:between|from)? ?(?:second )?{_NUMBER} ?(?:s|secs?|seconds?)? ?(?:-|to|and|until|till) ?"
    rf"(?:second )?{_NUMBER} ?(?:s|secs?|seconds?)\b"
    rf"|\b(?:between|from) (?:second )?{_NUMBER} (?:to|and|until|till) (?:second )?{_NUMBER}\b"
    r"(?! ?(?:%|percent|°|minutes?|min))"
)


def moment(question: str) -> float | None:
    """The one second that the question is about, if it names one. For "between 90 and 150 s" the
    middle: the answer says which second it describes."""
    text = normalise(question)
    if window(question) is not None:
        return None  # "the last 300 seconds"
    period = _PERIOD.search(text)
    if period is not None:
        start_s, end_s = (float(g) for g in period.groups() if g is not None)
        return (start_s + end_s) / 2 if start_s < end_s else None
    for pattern, unit_s in ((_SECOND, 1.0), (_MINUTE, 60.0)):
        named = {float(next(g for g in found.groups() if g)) for found in pattern.finditer(text)}
        if named:
            return named.pop() * unit_s if len(named) == 1 else None
    return None


def asks_about_waiting(question: str, *, about_a_machine: bool) -> bool:
    """Whether the cause of a standstill may be what the user wants. It may say yes too often:
    `waiting` adds something only if the machine waits and a neighbour is down."""
    text = normalise(question)
    cause, standstill = _CAUSE.search(text), _STANDSTILL.search(text)
    return bool((cause or standstill) if about_a_machine else (cause and standstill))


def down_neighbours(
    asset_id: str, states: Mapping[str, str], flow: Iterable[tuple[str, str]]
) -> list[str]:
    """The machines that keep this one waiting. A neighbour that waits for the same reason passes
    the question on. If any neighbour still runs, waiting is part of the normal rhythm."""
    state = states.get(asset_id)
    if state not in WAITING:
        return []
    # Without parts: look at those before it. Without room: at those after it.
    links = [(b, a) if state == OperatingState.STARVED else (a, b) for a, b in flow]
    found: list[str] = []
    seen, todo = {asset_id}, [asset_id]
    while todo:
        here = todo.pop(0)
        beside = [other for one, other in links if one == here]
        if any(states.get(b) not in DOWN and states.get(b) != state for b in beside):
            continue
        for b in beside:
            if b in seen:
                continue
            seen.add(b)
            (found if states[b] in DOWN else todo).append(b)
    return found


def material_flow(config: FactoryConfig) -> list[tuple[str, str]]:
    return [(f["source"], f["target"]) for f in topology(config)["feeds"]]


async def waiting(ask: Ask, question: str) -> Reply | None:
    """What keeps the machines in `ask` waiting, at the moment that the question names or now.
    None if none of them waits, or if no neighbour is down."""
    when = moment(question)
    if when is None and other_window(question):
        return None  # about a period: the present would mislead
    latest = ask.now.time_s if when is None else min(when, ask.now.time_s)
    stored = await ask.sources.history.machine_states(ask.run_id, latest)
    if stored is None:
        return None  # old telemetry is removed
    time_s, states = stored
    flow = material_flow(ask.sources.config)
    groups: dict[tuple[str, tuple[str, ...]], list[str]] = {}
    for asset_id in ask.assets:
        causes = tuple(down_neighbours(asset_id, states, flow))
        if causes:
            groups.setdefault((states[asset_id], causes), []).append(asset_id)
    if not groups:
        return None
    reply, shown = Reply(""), dict.fromkeys(c for _, causes in groups for c in causes)
    why = {c: await _why_down(ask, c, time_s) for c in shown}
    reply.answer = " ".join(
        _sentence(time_s, state, assets, causes, states, why)
        for (state, causes), assets in groups.items()
    )
    waits = [a for assets in groups.values() for a in assets]
    rows: list[dict[str, object]] = [
        {"asset_id": a, "operating_state": states[a]} for a in [*waits, *shown]
    ]
    reply.evidence.append(
        evidence(
            "postgresql",
            "Why it waits: states of the machines and their neighbours",
            "asset_states and commands (run_id, simulated_time), material flow of factory.yaml",
            {"run_id": ask.run_id, "at_s": time_s},
            rows,
            ask.now,
        )
    )
    return reply


async def _why_down(ask: Ask, asset_id: str, time_s: float) -> str:
    """ ": stopped by the twin at 340 s (Belt jammed)", or nothing if no command stopped it."""
    history = ask.sources.history
    commands: list[m.CommandState] = await history.commands(
        ask.run_id, asset_id, actions=["StopAsset", "StartAsset"], to_s=time_s, limit=MAX_READ
    )
    period = down_period(commands)
    if period is None or period.restarted is not None:
        return ""
    stop = period.stop
    if stop.origin != "TWIN":
        return f": stopped by an {stop.origin.lower()} at {at(stop.decided_at_s or 0.0)}"
    # Only the decision has the twin's reason.
    decided = await history.events(
        ask.run_id, asset_id, event_types=["ControlDecision"], to_s=time_s, limit=MAX_READ
    )
    reason = next(
        (
            payload(e).get("reason")
            for e in decided.events
            if payload(e).get("command_id") == stop.command_id
        ),
        None,
    )
    why = f" ({reason})" if reason else ""
    return f": stopped by the twin at {at(stop.decided_at_s or 0.0)}{why}"


def _sentence(
    time_s: float,
    state: str,
    assets: Sequence[str],
    causes: Sequence[str],
    states: Mapping[str, str],
    why: Mapping[str, str],
) -> str:
    one, starved = len(assets) == 1, state == OperatingState.STARVED
    if starved:
        lacks = "it gets no parts" if one else "they get no parts"
    else:
        lacks = "it has no room for finished parts" if one else "they have no room for theirs"
    place = f"{'before' if starved else 'after'} {'it' if one else 'them'} in the line"
    down = joined([f"{c}, {place}, {is_state(states[c])}{why[c]}" for c in causes])
    be = "is" if one else "are"
    return f"At {at(time_s)} {joined(assets)} {be} {state} ({lacks}), because {down}."
