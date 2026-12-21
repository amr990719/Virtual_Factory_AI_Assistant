"""Demo mode: a deterministic intent router. Not a language model, and it says so.

It matches words, so it misreads what it wasn't written for. It is careful about questions that
sound like a supported one but ask for something else: those are unsupported.
"""

import re
from collections.abc import Iterable

from .guard import normalise
from .plan import (
    DEFAULT_WINDOW_S,
    MAX_ASSETS,
    MAX_WINDOW_S,
    MIN_WINDOW_S,
    NEEDS_ASSET,
    Intent,
    QueryPlan,
    Reference,
    unsupported,
)

_NUMBERS = {
    "a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6,
    "seven": 7, "eight": 8, "nine": 9, "ten": 10, "twelve": 12, "fifteen": 15, "twenty": 20,
    "thirty": 30, "forty": 40, "forty-five": 45, "sixty": 60, "ninety": 90, "half an": 0.5,
    "couple of": 2, "a couple of": 2, "few": 5,
}  # fmt: skip
_UNITS = {"second": 1, "sec": 1, "s": 1, "minute": 60, "min": 60, "hour": 3600, "h": 3600}
_WINDOW = re.compile(
    r"\b(?:last|past|previous|recent)\s+"
    r"(?:(\d+(?:\.\d+)?|half an|forty-five|(?:a )?couple of|[a-z]+)\s*)?"
    r"(?:simulated\s+)?(second|sec|s|minute|min|hour|h)s?\b"
)
_WHOLE_RUN = re.compile(
    r"\b(?:(?:this|the|whole|entire) (?:whole |entire )?run|since the (?:start|beginning)|so far|"
    r"from the (?:start|beginning))\b"
)
# Windows that don't end now. The tools can only look back from now, and the answer says so.
_OTHER_WINDOW = re.compile(
    r"\bfirst (?:\d+|[a-z-]+) (?:simulated )?(?:second|sec|minute|min|hour)s?\b"
    r"|\bbetween\b.*\d.*\band\b.*\d|\bfrom\b.{0,20}\d+.*\b(?:to|until|till)\b.*\d"
    r"|\b(?:before|after|since|until|at|around)\s+(?:second |minute |t ?= ?)?\d+(?:\.\d+)?"
    r"\s*(?:s|sec|seconds?|min|minutes?)?\b(?!\s*(?:°|c\b|%|percent))"
    r"|\b(?:second|minute) \d+\b|\bago\b|\byesterday\b"
)

_ASSET = r"(?:cnc|robot|conv|conveyor)[\s_-]*\d+"
_DOWN = (
    r"(?:stop|stopped|stopping|stoppage|halt|halted|shut|shutdown|tripp?(?:ed|ing)?|down|"
    r"standing still|idle|offline)"
)
_NOT_RUNNING = (
    r"(?:not|isn't|wasn't|stopped|aren't|weren't)\b.*\b(?:running|moving|working|producing|"
    r"operating|turning|going)"
)
# Ordered: the first match wins. "Why" before "stopped", "first suspect" before "temperature".
_RULES: tuple[tuple[Intent, re.Pattern[str]], ...] = tuple(
    (intent, re.compile(pattern))
    for intent, pattern in (
        # Why it was slowed down or cooled harder: the decisions and their reasons.
        (Intent.EVENT_TIMELINE, r"\bwhy\b.*\b(?:slow\w*|derat\w*|speed|coolant|boost|pace)\b"),
        (Intent.EXPLAIN_STOP, rf"\b(?:why|how come)\b.*\b(?:{_DOWN}|{_NOT_RUNNING})\b"
            r"|\bpull(?:ed)? the plug\b|\bwhich (?:rule|alert|command)\b.*\b(?:stop\w*|trip\w*|"
            r"shut)\b"
            rf"|\b(?:reason|cause)\b.*\b{_DOWN}\b|\bwhat (?:caused|made|triggered|led to)\b.*\b"
            rf"{_DOWN}\b|\b(?:who|what) (?:stopped|halted|tripped|shut)\b"
            rf"|\bwhen (?:did|was|were)\b.{{0,30}}\b{_DOWN}\b"
            r"|\bdid (?:the )?(?:anyone|anybody|someone|somebody|twin|operator|an operator) "
            r"(?:stop|halt|shut)\b"),
        (Intent.FIRST_SUSPICION, r"\b(?:first|earliest|initially|start(?:ed)? to)\b.*"
            r"\b(?:suspect\w*|notic\w*|detect\w*|flag\w*|warn\w*|alert\w*|advisor\w*|alarm\w*|"
            r"spot\w*|recogni[sz]e\w*|pick(?:ed)? up|catch|caught|doubt\w*)\b"
            r"|\b(?:when|how (?:early|soon)|at what (?:point|time|moment)|"
            r"how long (?:did it take|until))"
            r"\b.*\b(?:doubt\w*|catch|caught|pick(?:ed)? up|see|saw)\b"
            r"|\bwhen\b.*\b(?:suspect\w*|notice\w*|detect\w*|spot\w*|flag\w*)\b"
            r"|\bexpect(?:ed|ation|s)?\b.*\b(?:actual|measured|real|observed)\b"
            r"|\b(?:actual|measured|real|observed)\b.*\bexpect(?:ed|ation|s)?\b"
            r"|\b(?:far off|deviat\w*|differ\w*|than)\b.*\bexpect(?:ed|ation|s)?\b"),
        (Intent.REPAIR, r"\b(?:repair|repairs|repairing|repaired|fix|fixes|fixing|fixed|"
            r"work orders?|maintenance|downtime|out of service|out of action)\b"
            r"|\bhow long\b.*\b(?:down|stopped|idle|offline|standing|been out)\b"
            r"|\bengineer\b.*\b(?:working|on it|assigned|find|found|change|changed|do|done|"
            r"finished)\b|\bworking on (?:it|cnc|robot|conv)"
            r"|\b(?:sent|dispatched|assigned) to\b|\bstandstill\b|\b(?:lost|loses?) \w+ (?:time|"
            r"minutes)"
            r"|\bproduction time\b"),
        (Intent.DOWNSTREAM, r"\b(?:downstream|depend|depends|depending|dependent|dependents|"
            r"impact|impacted|impacts|affected|affects?|knock-on|fed by|suffers?|rely|relies|"
            r"reliant|"
            r"starves?|hit next)\b|\bruns? out of (?:work|parts|material)\b"
            rf"|\bparts? go (?:after|from|next)\b|\bwhere\b.*\b(?:go|goes) (?:after|from) {_ASSET}"
            r"|\bfeeds?\b(?:\s+(?:in)?to\b|\s*[?.!]?$)"
            rf"|\bcomes? (?:after|behind)\b|\bafter {_ASSET}\b.*\b(?:line|flow)\b"
            r"|\bwhat happens if\b"),
        (Intent.LOCATION, r"\bwhere\b(?!.*\b(?:temperature|alert|reading|problem|fault)s?\b)"
            r"|\bwho\b.*\b(?:responsible|in charge|owns?|looks? after|takes? care|call|contact|"
            r"ask|talk to|speak to|notify)\b|\bwhose\b|\bcontact (?:person|for)\b|\bwhich way\b"
            r"|\b(?:which|what) (?:part|section|corner|end) of the (?:plant|factory|floor|hall)\b"
            r"|\bresponsib|\bin charge of\b|\b(?:which|what) area\b|\blocated\b|\blocation\b"),
        (Intent.ABNORMAL_SENSORS, r"\b(?:sensors?|probes?|readings?|measurements?|values?)\b.*"
            r"\b(?:acting up|misbehav\w*|odd|weird|suspicious|abnormal|alarm\w*|alerting|"
            r"out of range|outside|thresholds?|limits?|bad|wrong|"
            r"high|low|above|below|exceed\w*|over|strange|unusual|warning)\b"
            r"|\b(?:at|above|over) (?:what|which) \w+\b.*\b(?:warn\w*|alarm\w*|trip\w*|critical)\b"
            r"|\babnormal\b|\bthresholds?\b|\bout of range\b|\b(?:warning|critical|alarm) "
            r"(?:limits?|levels?)\b|\b(?:what|which)\b.*\blimits?\b"),
        (Intent.EVENT_TIMELINE, r"\bwhat(?:'s| has| have)? happened\b|\btimeline\b|\bevents?\b"
            r"|\bhistory\b|\blogs?\b|\bwalk me through\b|\bdid (?:i|we) miss\b|\bbeen through\b|"
            r"\bhappened (?:to|at|on|with)\b"
            r"|\bwhat (?:went on|occurred|has changed|changed)\b|\b(?:has|have|had) been "
            r"(?:going on|happening)\b|\bwas (?:going on|happening)\b|\b(?:going on|happening)\b"
            r".*\b(?:last|past)\b|\balerts? (?:were|was|got|have been|has been) \w+\b"),
        (Intent.TELEMETRY_TREND, r"\btrends?\b|\btemperatures?\b|\bvibrations?\b|\breadings?\b"
            r"|\btelemetry\b|\bpower\b|\bspeed\b|\bcurrent draw\b|\bmotor current\b"
            r"|\bhow (?:hot|warm|fast)\b|\b(?:hotter|warmer|cooler|colder|heating|overheating|"
            r"cooling down|warming)\b|\bdeveloped\b|\bover the (?:last|past)\b"),
        (Intent.MACHINE_STATUS, r"\bproblems?\b|\bissues?\b|\bwrong\b|\bfault(?:s|y)?\b|\bstatus\b"
            r"|\bhealth|\balarms?\b|\balerts?\b|\bstate\b|\brunning\b|\bstopped\b|\bok\b|\bokay\b"
            r"|\bfine\b|\bdoing\b|\bgoing on\b|\btrouble\b|\bfailing\b|\bfailed\b|\bbroken\b"
            r"|\boverview\b|\boperational\b|\bworking\b|\bneeds? attention\b|\bdown\b"
            r"|\bup with\b|\bworr(?:y|ied|ying)\b|\bconcern\w*\b|\bin order\b|\ball good\b|"
            r"\bhappening\b"),
    )
)  # fmt: skip
_NUMBER_WORD = re.compile(r"\b(cnc|robot|conv|conveyor) (?:number |no\.? ?|nr\.? ?|#)(?=\d)")
_FACTORY_WORDS = re.compile(
    r"\b(?:machines?|cnc|robots?|conveyors?|conv|assets?|sensors?|factory|plant|line|engineers?|"
    r"alerts?|twin|floor|shop|work orders?|readings?|temperatures?|equipment|anything|"
    r"everything|stations?|probes?|parts?|cnc\d+|[a-z]+-\d+)\b"
)
_PRONOUN = re.compile(
    r"\b(?:it|its|it's|this|that|the same|him|her|the machine|the asset|the one)\b"
)
_SINGULAR = re.compile(r"\b(?:it|its|it's|the machine|the asset)\b")
_POINTING = re.compile(
    r"\b(?:this|that|the selected|the highlighted)\s+(?:machine|asset|one|robot|conveyor|cnc)\b"
)
# Outside the factory's data, or close to a supported question but not it.
_OUT_OF_SCOPE = re.compile(
    r"\b(?:predict\w*|forecast\w*|next (?:week|month|year|failure|stop)|tomorrow|this week|"
    r"weather|poem|joke|story|recipe|stock|price|cost|costs|money|euros?|dollars?|salary|"
    r"revenue|profit|translate|"
    r"should (?:i|we)(?! (?:call|contact|ask|talk|speak|notify|tell))|"
    r"recommend\w*|advice|opinion|best|worst|"
    r"better|bought|buy|purchased?|installed|manufacturer|oee|parts? (?:did|does|has|have|were)|"
    r"how many parts|pieces|energy|kwh|consum\w+|upstream|scheduled|planned faults?|"
    r"how (?:do|can|would|to|should) (?:i|we|you)|how to|safe to|not responsible|"
    r"nobody|no one|except|other than|instead of|"
    r"(?:which|what|who) (?:operator|shift|worker)|efficiency|wear|latent|hidden|true state|"
    r"simulator|seed|random)\b"
    rf"|\bfeeds?\s+(?:the\s+)?{_ASSET}|\b(?:what|which|who)\b.*\bbefore {_ASSET}"
    r"|\bwhat if\b"
)
# "Which machines ..." with a condition that no template can filter by.
_WHICH_OTHERS = re.compile(
    r"\b(?:which|what|list|show)\b.*\b(?:machines?|assets?|cncs|robots|conveyors)\b.*"
    r"(?:\b(?:no|without(?: any)?|zero) (?:problems?|issues?|faults?|alerts?|alarms?)\b"
    r"|\b(?:more|less|over|under|above|below) (?:than )?\d|\binjected\b)"
)
_FUTURE = re.compile(r"\b(?:will|going to|won't|'ll|about to)\b")
_HYPOTHETICAL = re.compile(r"\b(?:affected|impacted|affects?|impacts?|depends?|suffers?)\b")
_COUNT = re.compile(
    r"\bhow (?:many|often)\b(?! (?:machines?|assets?|cncs?|robots?|conveyors?|sensors?)\b)"
)
# "And CNC-02?", "What about it?", "CNC-01.": the question before, for another asset.
_SAME_AGAIN = re.compile(
    r"^(?:and|or|ok|okay|so|now|then|sorry|i mean|i meant|what about|how about|same for|the same "
    r"for|for|on|with|only|just|also|the|both|please|,|\s)*$"
)


_SPELLING = (
    (re.compile(r"\btemp(?:s|\.|erture|rature|reature|eratur|arature|)\b"), "temperature"),
    (re.compile(r"\bvib(?:s|\.|ration|ratoin|)\b"), "vibration"),
    (re.compile(r"\b(who|what|where|when|how)s\b"), r"\1's"),
    (re.compile(r"\bdont\b"), "don't"),
    (re.compile(r"\bisnt\b"), "isn't"),
)


def _repair_spelling(text: str) -> str:
    """The slips that matter most: whos, temp, temprature."""
    for pattern, correct in _SPELLING:
        text = pattern.sub(correct, text)
    return text


# "machine 7", "CNC 01a", "the second CNC": which asset that is, only the user knows.
_UNCLEAR_NAME = re.compile(
    r"\b(?:(?:machine|asset|station|unit|mill|lathe|belt) (?:number |no\.? ?|nr\.? ?|#)?\d+\w*"
    r"|(?:cnc|robot|conv|conveyor)[\s_-]*\d+[a-z]\w*"
    r"|(?:cnc|robot|conv|conveyor) (?:one|two|three|four|five|six|seven|eight|nine|ten)"
    r"|(?:first|second|third|fourth|fifth|sixth|last|other|left|right|2nd|3rd|[4-9]th) "
    r"(?:cnc|robot|conveyor|machine|asset)|1st (?:cnc|robot|conveyor|machine|asset))\b"
)


def unclear_name(question: str) -> str | None:
    """How the question names an asset, if that isn't one of the IDs."""
    match = _UNCLEAR_NAME.search(normalise(question))
    return None if match is None else match.group()


def mentioned_assets(question: str, known: Iterable[str]) -> tuple[list[str], list[str]]:
    """IDs named in the question, known or not, and kinds named without a number ("the CNC")."""
    text = _NUMBER_WORD.sub(r"\1 ", normalise(question))
    found: list[tuple[int, str]] = []
    for match in re.finditer(r"\b(cnc|robot|conv|conveyor)s?[\s_-]*0*(\d{1,4})\b", text):
        kind, number = match.groups()
        prefix = "CONV" if kind.startswith("conv") else kind.upper()
        found.append((match.start(), f"{prefix}-{int(number):02d}"))
    for asset_id in known:
        at = re.search(rf"\b{re.escape(asset_id.lower())}\b", text)
        if at is not None:
            found.append((at.start(), asset_id))
    bare = [
        k.upper().replace("CONVEYOR", "CONV")
        for k in re.findall(r"\b(cnc|robot|conveyor)s?\b(?![\s_-]*\d)", text)
    ]
    return list(dict.fromkeys(asset_id for _, asset_id in sorted(found))), bare


def window(question: str) -> int | None:
    """Seconds before now, if the question says so."""
    text = normalise(question)
    match = _WINDOW.search(text)
    if match is None:
        return MAX_WINDOW_S if _WHOLE_RUN.search(text) else None
    amount_text, unit = match.groups()
    if amount_text is None:
        amount = 1.0
    elif amount_text in _NUMBERS:
        amount = _NUMBERS[amount_text]
    else:
        try:
            amount = float(amount_text)
        except ValueError:
            return None
    return int(min(MAX_WINDOW_S, max(MIN_WINDOW_S, amount * _UNITS[unit])))


def other_window(question: str) -> bool:
    """The question names a period that isn't "the last N minutes"."""
    text = normalise(question)
    return _WINDOW.search(text) is None and _OTHER_WINDOW.search(text) is not None


def continues(question: str, known_assets: Iterable[str]) -> bool:
    """It only names assets: "And CNC-02?", or the answer to "Which asset do you mean?"."""
    text = normalise(question)
    rest = re.sub(r"\b(?:cnc|robot|conv|conveyor)s?[\s_-]*\d{1,4}\b", "", text)
    for asset_id in known_assets:
        rest = rest.replace(asset_id.lower(), "")
    return rest != text and _SAME_AGAIN.match(re.sub(r"[?.!]", " ", rest)) is not None


def route(question: str, known_assets: Iterable[str], previous: Intent | None = None) -> QueryPlan:
    """`previous`: the intent of the question before, for "And CNC-02?"."""
    text = _repair_spelling(normalise(question))
    known = list(known_assets)
    if _OUT_OF_SCOPE.search(text) or _WHICH_OTHERS.search(text):
        return unsupported()
    if _FUTURE.search(text) and not _HYPOTHETICAL.search(text):
        return unsupported()
    intent = next((i for i, pattern in _RULES if pattern.search(text)), None)
    if _COUNT.search(text):
        return unsupported()  # a template doesn't count
    if intent is None and previous is not None and continues(question, known):
        intent = previous
    if intent is None:
        return unsupported()
    assets = [a for a in mentioned_assets(text, known)[0] if a in known][:MAX_ASSETS]
    if not assets and not _FACTORY_WORDS.search(text) and not _PRONOUN.search(text):
        return unsupported()  # "what is the status of the world economy?"
    reference: Reference = "NONE"
    if assets:
        reference = "NAMED"
    elif _POINTING.search(text):
        reference = "SELECTED"
    elif _PRONOUN.search(text) and (intent in NEEDS_ASSET or _SINGULAR.search(text)):
        reference = "PREVIOUS"
    seconds = window(text)
    if seconds is None and intent in (Intent.EVENT_TIMELINE, Intent.TELEMETRY_TREND):
        seconds = DEFAULT_WINDOW_S
    return QueryPlan(
        kind="template",
        intent=intent,
        asset_ids=assets,
        reference=reference,
        window_s=seconds,
        cypher=None,
    )
