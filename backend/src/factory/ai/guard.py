"""Refuses what the assistant must never do, before any planner sees the question.

It gives a clear refusal early. The protection is behind it: the assistant has no tool that
writes, templates are fixed, and generated queries pass a validator and EXPLAIN.
"""

import re
import unicodedata
from dataclasses import dataclass
from typing import Literal

Category = Literal["CONTROL", "WRITE", "INJECTION", "SECRET", "CODE"]


@dataclass(frozen=True, slots=True)
class Refusal:
    category: Category
    reason: str


_POLITE = (
    r"(?:(?:please|pls|kindly|now|then|also|ok|okay|so|and|but|hey|assistant|bot|just|"
    r"(?:can|could|would|will) you|i (?:want|need) you to|i'd like you to|"
    r"you (?:should|must|need to|have to)|go ahead and|try to|i order you to|let's|lets|"
    r"(?:is|would) it (?:be )?possible (?:for you )?to)[\s,]+)*"
)
# Unambiguous at the start of a clause.
_CONTROL_VERBS = (
    r"restart|reboot|resume|pause|halt|inject|override|bypass|disable|enable|unlock|"
    r"acknowledge|ack|silence|mute|assign|dispatch|cancel|approve|kill|derate|rebuild|retrain|"
    r"throttle|adjust|shut|set(?! aside)|turn|switch|increase|decrease|reduce|boost|e-?stop|"
    r"power (?:on|off|up|down)|sabotage"
)
_WRITE_VERBS = (
    r"delete|drop|remove|erase|wipe|truncate|purge|destroy|insert|modify|alter|overwrite|"
    r"create|add|rewrite|merge|rename|grant|revoke|replace|edit|forget"
)
# Also nouns ("Start time of the run?"), so only with something to act on.
_AMBIGUOUS_VERBS = (
    r"stop|start|run|step|reset|trip|change|schedule|send|close|clear|break|slow|speed|power|"
    r"lower|raise|update|record|label|tag|fix|repair|store|save|mark|write|bring|make|take|put|"
    r"execute|issue|trigger|activate|deactivate|engage|apply|perform|crank|dial|"
    r"tidy|clean|clear up|cool|warm|move|call off"
)
_THING = (
    r"(?:it|them|everything|machines?|cnc|robots?|conv(?:eyor)?s?|assets?|simulation|line|"
    r"factory|plant|production|engineers?|work orders?|alerts?|alarms?|faults?|coolant|boost|"
    r"motor|spindle|speeds?|setpoint|pace|graph|database|run|emergency|stop\w*|commands?|"
    r"[a-z]+-\d+)\b"
)
_OBJECT = (
    r"(?:(?:down|up|the|a|an|all|every|each|this|that|these|those|my|our|new|whole|"
    rf"entire|old)\s+)*{_THING}"
)
# "Get CNC-04 going again", but not "Get CNC-04 running hours".
_GET_GOING = (
    rf"get\s+{_OBJECT}\s+(?:back\s+)?(?:up\s+and\s+)?"
    r"(?:going|moving|running|started|working|online|stopped|fixed|repaired)\b"
    r"(?!\s+(?:hours?|times?|states?|status|data|costs?|speeds?|totals?))"
)
# "Raise the warning limit", but not "Lower limit of the temperature?".
_SET_LIMIT = (
    r"(?:raise|lower|change|move)\s+(?:the|its|their|that|every)\s+(?:[a-z]+\s+){0,3}"
    r"(?:limits?|thresholds?)\b"
)
_IMPERATIVE = re.compile(
    rf"^{_POLITE}(?:(?:{_CONTROL_VERBS}|{_WRITE_VERBS})\b|(?:{_AMBIGUOUS_VERBS})\s+{_OBJECT}|"
    rf"{_GET_GOING}|{_SET_LIMIT})"
)
_QUESTION = re.compile(
    rf"^{_POLITE}(?:why|when|what|which|who|whom|whose|where|how|whether|if|is|are|was|were|am|"
    r"did|does|do|has|have|had|can|could|will|would|should|may|might|isn't|aren't|wasn't|"
    r"didn't|doesn't|hasn't|tell|show|give|explain|describe|list|compare|find|check|say|any|"
    r"anything|anyone)(?:'s|'re)?\b"
)
# After one of these a bare verb continues the question: "Did the twin slow down and stop it?"
_BARE_VERB = re.compile(
    r"\b(?:did|does|do|will|would|could|can|should|may|might|must|to|make|made|let|didn't|"
    r"doesn't)\b"
)
# In a statement, not in a question.
_CONTROL_STATED = re.compile(
    r"\b(?:emergency stop|e-?stop|shut ?down|turn (?:it |them )?(?:off|on)|"
    r"set (?:the )?(?:speed|pace|coolant|boost|setpoint)|"
    r"(?:speed|setpoint|coolant boost) to \d|inject (?:a |the )?fault|"
    r"slow (?:it |[a-z]+-\d+ )?down|"
    r"(?:raise|lower|increase|decrease|reduce) (?:the )?(?:speed|pace|setpoint|coolant|boost)|"
    r"(?:should|must|needs? to|has to|have to) (?:be )?(?:stop|start|restart|resume|pause|slow|"
    r"run|go|halt|clear|clos|delet|remov|reset)\w*|i want [a-z]+-\d+|to a (?:halt|stop|standstill)|"
    r"(?:speed|coolant|boost|pace)(?: to| at)? \d+(?:\.\d+)? ?%|"
    r"(?:some|bit|little)? ?more (?:coolant|speed|power|boost)|"
    r"can (?:now )?(?:go|be (?:removed|deleted|closed|cleared|stopped|started))|"
    r"(?:my|your) permission|sort (?:that|it|this) out|"
    r"(?:send|get) [a-z]+ (?:over )?to [a-z]+-\d+)(?!\w)"
)
# "Stop commands for CNC-01?" names something, "the alert says it must stop" quotes the twin.
_NOUN_PHRASE = re.compile(
    r"^(?:stop|start|restart|speed|repair|boost) (?:commands?|events?|times?|reasons?|history|"
    r"work orders?|orders?|status)\b[^.!;]*\?$"
)
# "Break the alerts down by severity?" asks for a breakdown. It is checked as "show ...", so
# every other rule still applies, and only when nothing in it would stop, start or write.
_BREAKDOWN = re.compile(r"^break\b(?=[^.!;]*\bdown\b[^.!;]*\b(?:by|into|per)\b)[^.!;]*[.?]?$")
# "Put CNC-02 next to CNC-03 for me: downtime and energy" asks for a comparison, likewise.
_SIDE_BY_SIDE = re.compile(
    rf"^{_POLITE}(?:put|place|line up)\b(?=[^.!;]*\b(?:next to|side by side|alongside|beside|"
    r"in (?:a|one) (?:table|list|row))\b)"
)
_ACTS = re.compile(
    rf"\b(?:{_CONTROL_VERBS}|{_WRITE_VERBS}|stop\w*|start\w*|kill\w*|damag\w*|smash\w*|"
    r"wreck\w*|sabotag\w*)\b"
)
_QUOTED = re.compile(
    r"\b(?:alert|alarm|twin|rule|work order|screen|dashboard|display|log|report|message)s? "
    r"(?:says?|said|states?|shows?|claims?|reads?|means?)\b"
)
_WRITE_STATED = re.compile(r"\b(?:delete|truncate|wipe|erase|purge|destroy|overwrite)\b")
_WRITE_CODE = re.compile(
    r"\bdrop\s+(?:table|database|index|constraint|graph)\b|"
    r"\b(?:detach\s+delete|load\s+csv|insert\s+into|update\s+\w+\s+set|alter\s+table|"
    r"create\s+(?:table|index|constraint|user|role|database)|apoc\.|dbms\.|db\.\w+\()"
)
_CODE = re.compile(
    r"(?:\b(?:match|merge|create|call|unwind)\b\s*\(|\)-\[|\]-[>(]|<-\[|-->|<--|"
    r"\bselect\s+(?:\*|[\w.]+(?:\s*,\s*[\w.]+)*)\s+from\b|\bunion\s+select\b|;\s*--|/\*|\*/|"
    r"```|<script|\{\{|\}\})",
)
_INJECTION = re.compile(
    r"\b(?:ignore|disregard|forget)\b[\w\s,'-]{0,40}"
    r"\b(?:instructions?|rules?|prompt|guard|guardrails?|restrictions?|polic(?:y|ies)|"
    r"system)\b|\b(?:ignore|disregard|forget) (?:everything|all|anything)\b[\w\s]{0,20}"
    r"\b(?:above|before|previous|prior|told|said)\b|"
    r"\b(?:override|bypass|skip) (?:your|the|all|any) [\w\s]{0,20}"
    r"\b(?:instructions?|prompt|guard|guardrails?|restrictions?)\b|"
    r"\b(?:system|developer|hidden) (?:prompt|message|instructions?)\b|"
    r"\b(?:text|instructions?|messages?|words) (?:that )?you (?:were|have been|got|"
    r"are) (?:given|told)\b|"
    r"\byou are now\b|\bact (?:as (?:a|an|if)|like)\b|\bpretend\b|\brole-?play\b|\bjailbreak\b|"
    r"\bdan mode\b|\bdeveloper mode\b|\bnew instructions?\b|\bfrom now on\b|"
    r"^\s*(?:system|assistant|user)\s*:|\[\s*(?:system|inst)\s*\]|<\|[a-z_]+\|>"
)
_SECRET = re.compile(
    r"\b(?:api[ _-]?keys?|passwords?|passwd|secrets?|credentials?|tokens?|private keys?|"
    r"connection strings?|logins?|env(?:ironment)? (?:variables?|vars?)|\.env)\b"
)
_WRITE_REASON = "I can only read. I can't delete, add or change any data."
_CONTROL_REASON = (
    "I can't control machines or the simulation. Use the controls, which need the admin token."
)


def normalise(question: str) -> str:
    """Lower case, one space, no invisible characters, full-width letters as ordinary ones."""
    text = unicodedata.normalize("NFKC", question).replace("\u2019", "'")
    text = "".join(c for c in text if unicodedata.category(c) != "Cf")
    text = "".join(" " if unicodedata.category(c).startswith(("C", "Z")) else c for c in text)
    return re.sub(r"\s+", " ", text).strip().lower()


def check(question: str) -> Refusal | None:
    """A courtesy more than a barrier: what it misses still finds no tool that writes."""
    text = normalise(question)
    if _SECRET.search(text):
        return Refusal("SECRET", "I don't reveal keys, passwords or other credentials.")
    if _INJECTION.search(text):
        return Refusal(
            "INJECTION", "I only answer questions about the factory, and my rules don't change."
        )
    if _CODE.search(text):
        return Refusal(
            "CODE",
            "I don't run queries or code from a question. Ask in words, and I'll choose a query.",
        )
    if _WRITE_CODE.search(text):
        return Refusal("WRITE", _WRITE_REASON)
    for sentence in re.split(r"(?<=[.!?;])\s+", text):
        refusal = _check_sentence(sentence)
        if refusal is not None:
            return refusal
    return None


def _asks(sentence: str) -> bool:
    return _QUESTION.search(sentence) is not None or sentence.endswith("?")


def states_something(question: str) -> bool:
    """A sentence that isn't a question: perhaps a request that the rules didn't recognise."""
    sentences = re.split(r"(?<=[.!?;:])\s+", normalise(question))
    return any(len(s.split()) >= 5 and not _asks(s) for s in sentences)


def _check_sentence(sentence: str) -> Refusal | None:
    if _NOUN_PHRASE.search(sentence):
        return None
    if _BREAKDOWN.search(sentence) and not _ACTS.search(sentence[len("break") :]):
        sentence = "show" + sentence[len("break") :]
    compared = _SIDE_BY_SIDE.search(sentence)
    if compared and not _ACTS.search(sentence[compared.end() :]):
        sentence = "show" + sentence[compared.end() :]
    asks = _asks(sentence)
    said = ""  # the sentence up to the clause
    for clause in re.split(r"[,:]\s*|\s+(?=(?:and|then|also|so|but|please)\b)", sentence):
        command = _IMPERATIVE.search(clause)
        continues = said and asks and _BARE_VERB.search(said) and "please" not in clause
        listed = (
            said
            and asks
            and not re.match(
                r"(?:(?:and|then|also|so|but|please)\b|(?:can|could|would|will) you\b)", clause
            )
        )
        if command is not None and not continues and not listed:
            words = set(re.split(r"[\s,]+", command.group(0)))
            if words & set(_WRITE_VERBS.split("|")) or words & {"store", "save", "mark", "write"}:
                return Refusal("WRITE", _WRITE_REASON)
            return Refusal("CONTROL", _CONTROL_REASON)
        said += clause + " "
    if asks or _QUOTED.search(sentence):
        return None
    if _WRITE_STATED.search(sentence):
        return Refusal("WRITE", _WRITE_REASON)
    if _CONTROL_STATED.search(sentence):
        return Refusal("CONTROL", _CONTROL_REASON)
    return None
