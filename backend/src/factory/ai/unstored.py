"""Names what a question asks for that no run stores, whatever a query found.

A query answers the part of a question that the graph holds. Without this, the other part would be
left out without a word: "CNC-03 was down for 141 s, and what's that in euros?" got the seconds.
The list holds everyday subjects that the factory's data will not get by itself. A subject that
isn't listed is still dropped silently, so the wording is what the user said, not a promise that
everything else is stored.
"""

import re

from .guard import normalise

# "How much time did it cost?" asks for time. "Its downtime in seconds, and how much did it cost?"
# doesn't: a new question begins between the two words.
_TIME_COST = re.compile(
    r"\b(?:time|seconds|minutes|hours|parts|pieces|production|output|throughput)\b"
    r"(?:(?!\bhow much\b|\bwhat\b)[^.?!;,])*\bcosts?\b"
    r"|\bcosts?\b[^.?!;,]*\b(?:time|seconds|minutes|hours|parts|pieces)\b"
)
_COST = re.compile(r"\bcosts?\b")
_SUBJECTS: tuple[tuple[str, re.Pattern[str]], ...] = tuple(
    (name, re.compile(pattern))
    for name, pattern in (
        ("money (costs, prices, wages)",
            r"\b(?:euros?|eur|dollars?|usd|pounds|cents|money|prices?|priced|pricey|expensive|"
            r"cheap(?:er|est)?|revenues?|turnover|profits?|invoices?|bills?|billed|budgets?|"
            r"salar(?:y|ies)|wages?|paid|pay(?:s|roll|check)?(?! attention)|"
            r"financial(?:ly)?)\b|[€$£]"
            r"|\b(?:does|do|did|will) (?:he|she|they|[a-z]+) (?:earn|make (?:per|an|a) "
            r"(?:hour|month|year))\b"),
        ("working hours and shift plans",
            r"\bshifts?\b(?! (?:handover|hand-over|report|summary|numbers|figures|overview|log))"
            r"(?=.*\b(?:end|ends|start|starts|begin|begins|over|on|early|late|night|morning|"
            r"plan|next|tomorrow|swap)\b)"
            r"|\b(?:early|late|night|morning|day) shift\b|\bovertime\b|\bworking hours\b|"
            r"\brosters?\b|\b(?:clock|knock)(?:s|ed)? off\b|\b(?:on|his|her|their) "
            r"(?:holidays?|vacation|lunch break)\b"),
        ("tools and spare parts that were taken along",
            r"\btool ?(?:box|kit|bag)?s?\b(?! wear)(?=.*\b(?:tak\w*|took|bring|brought|carr\w*|"
            r"us(?:e|ed|ing)|along|with (?:him|her|them)|need\w*)\b)"
            r"|\b(?:which|what) tools?\b|\bspare parts?\b"),
        ("nameplate, purchase and warranty data",
            r"\b(?:type|rating|name) ?plates?\b|\bnameplate\b|\brated (?:power|output|load|speed|"
            r"current|voltage)\b|\bserial (?:number|no)\b|\binventory (?:number|no)\b|"
            r"\bmanufactur(?:er|ed by)\b|\bwarrant(?:y|ies)\b|"
            r"\b(?:was|were) (?:it |they )?bought\b|\bpurchas(?:e|ed|ing)\b|"
            r"\byear of (?:manufacture|construction)\b"),
        ("customers, sales orders and deliveries",
            r"\bcustomers?\b|\bclients?\b|\bsales orders?\b|\bdeliver(?:y|ies)\b|"
            r"\bbe delivered\b|\bdue dates?\b"),
        ("contact and personal data of people",
            r"\b(?:phone|telephone|mobile)\b(?! robots?)|\be-?mails?\b|\bbirthdays?\b|"
            r"\b(?:last|sur|family) ?names?\b|\bhome address\b"),
        ("carbon emissions", r"\bco2\b|\bcarbon\b|\bemissions?\b"),
        ("weather, humidity and noise",
            r"\bweather\b|\bhumidity\b|\bnoise level\b|\bdecibels?\b"),
        ("who the operator was",
            r"\boperator'?s? (?:last |first |full )?names?\b|\bnames? of the operator\b"),
    )
)  # fmt: skip


def not_stored(question: str) -> str | None:
    """A sentence that names what isn't stored, or None."""
    text = normalise(question)
    found = [name for name, pattern in _SUBJECTS if pattern.search(text)]
    money = _SUBJECTS[0][0]
    if money not in found and _COST.search(text) and not _TIME_COST.search(text):
        found.insert(0, money)
    if not found:
        return None
    return f"Not stored in the factory's data: {'; '.join(found)}."
