"""What the server adds to an answer by itself: why a machine waits, and what isn't stored."""

import pytest

from factory.ai.llm import (
    BACK_AT_FULL_SPEED,
    SEPARATE_PERIODS,
    SLOWED_PERIOD,
    asks_about_slowing,
    asks_for_separate_periods,
    cypher_hints,
    for_the_machine,
)
from factory.ai.unstored import not_stored
from factory.ai.waiting import asks_about_waiting, down_neighbours, material_flow, moment
from factory.domain.config import FactoryConfig

ROBOTS = ("ROBOT-01", "ROBOT-02", "ROBOT-03")
CNCS = ("CNC-01", "CNC-02", "CNC-03", "CNC-04", "CNC-05")


def states(**changes: str) -> dict[str, str]:
    """Everything runs, except what is given. `CONV_01="STOPPED"`."""
    running = dict.fromkeys([*CNCS, *ROBOTS, "CONV-01", "CONV-02"], "RUNNING")
    return {**running, **{k.replace("_", "-"): v for k, v in changes.items()}}


def group(names: tuple[str, ...], state: str) -> dict[str, str]:
    return {n.replace("-", "_"): state for n in names}


def test_a_waiting_machine_is_kept_by_the_neighbour_that_is_down(config: FactoryConfig) -> None:
    flow = material_flow(config)
    jam = states(CONV_01="MAINTENANCE", CNC_02="BLOCKED", **group(ROBOTS, "STARVED"))
    assert down_neighbours("ROBOT-02", jam, flow) == ["CONV-01"]  # no parts: look before it
    assert down_neighbours("CNC-02", jam, flow) == ["CONV-01"]  # no room: look after it
    assert down_neighbours("CNC-01", jam, flow) == []  # it runs
    assert down_neighbours("CONV-01", jam, flow) == []  # it has its own records


def test_the_cause_is_followed_through_machines_that_wait_too(config: FactoryConfig) -> None:
    flow = material_flow(config)
    first = states(CONV_01="STOPPED", CONV_02="STARVED", **group(ROBOTS, "STARVED"))
    assert down_neighbours("CONV-02", first, flow) == ["CONV-01"]
    last = states(CONV_02="MAINTENANCE", CONV_01="BLOCKED", **group((*ROBOTS, *CNCS), "BLOCKED"))
    assert down_neighbours("CNC-04", last, flow) == ["CONV-02"]


def test_no_machine_is_blamed_for_the_normal_rhythm(config: FactoryConfig) -> None:
    """CONV-01 waits a moment between two parts, whether or not one of five CNCs is down."""
    flow = material_flow(config)
    assert down_neighbours("CONV-01", states(CONV_01="STARVED", CNC_01="STOPPED"), flow) == []
    assert down_neighbours("ROBOT-01", states(ROBOT_01="STARVED"), flow) == []
    assert down_neighbours("ROBOT-01", {}, flow) == []
    alone = states(CONV_01="STARVED", **group(CNCS, "STOPPED"))
    assert down_neighbours("CONV-01", alone, flow) == list(CNCS)


@pytest.mark.parametrize(
    ("question", "second"),
    [
        ("At second 644 cnc-05 wasn't working although it was fine. Why?", 644),
        ("what kept ROBOT-01 from working around 369 s?", 369),
        ("Around t=114 robot-02 stood still. What was behind that?", 114),
        ("CNC-04 did nothing at 644 seconds. Why?", 644),
        ("Why was robot 2 idle at minute 5?", 300),
        ("Robots between 570 and 650 seconds: why are they idle?", 610),
        ("at 100-160 s robot 1 was idle. What's the reason?", 130),
        ("From 630 to 655 s the CNCs aren't producing. Why is that?", 642.5),
        ("From 90 to 100 percent, why?", None),
        ("why is ROBOT-03 idle right now?", None),
        ("Why did CNC-02 wait up to second 600?", None),
        ("Why did CNC-02 wait in the last 300 seconds?", None),
        ("Why did CNC-02 wait at 100 s and again at 200 s?", None),
        ("Was CNC-05 at 70 percent, and why?", None),
    ],
)
def test_the_second_that_a_question_is_about(question: str, second: float | None) -> None:
    assert moment(question) == second


def test_only_questions_about_a_standstill_look_for_its_cause() -> None:
    for question in ("ROBOT-01 is healthy but does nothing. What's the real reason?",
                     "What would have to be fixed so that robot-02 can work again?",
                     "Which other machine is to blame for robot 3 standing around?"):  # fmt: skip
        assert asks_about_waiting(question, about_a_machine=True)
    for question in ("What's the mean temperature of robot 2 so far?", "Where is ROBOT-02?"):
        assert not asks_about_waiting(question, about_a_machine=True)
    assert not asks_about_waiting("Why was the alarm raised?", about_a_machine=False)
    assert asks_about_waiting("Why is the line standing still?", about_a_machine=False)


@pytest.mark.parametrize(
    ("question", "named"),
    [
        ("How many seconds was CNC-03 down, and what's that in lost revenue?", "money"),
        ("Energy of conveyor 2 in kWh and in €?", "money"),
        ("Who got the job on CNC-05, and what does she earn per hour?", "money"),
        ("how much does the downtime of CNC-03 cost us?", "money"),
        ("CNC-04's downtime in seconds, and how much did the repair cost?", "money"),
        ("CNC-04's downtime in seconds and what did the repair cost?", "money"),
        ("Who is assigned to CNC-01, and when does that person's shift end?", "shift plans"),
        ("which engineer went to conveyor 1 and which tools did he take along?", "tools"),
        ("energy of CNC-05, and its rated power according to the type plate?", "nameplate"),
        ("Which customer are these parts for?", "customers"),
    ],
)
def test_what_no_run_stores_is_named(question: str, named: str) -> None:
    sentence = not_stored(question)
    assert sentence is not None and named in sentence and sentence.startswith("Not stored")


@pytest.mark.parametrize(
    "question",
    [
        "who sorted it out and how much time did that cost?",
        "How many finished parts did the jam cost?",
        "shift handover for CNC-01: condition, alarm text and engineer please",
        "Shift numbers please: finished parts, scrap, energy and total downtime.",
        "when exactly was CONV-01 rated critical for the first time, and why?",
        "The repair of CONV-01: name of the engineer, required skill?",
        "parts per hour at the moment?",
        "CNC-02 has earned a break, let it cool its heels.",
        "which operator commands were there, and when?",
    ],
)
def test_stored_facts_are_never_called_missing(question: str) -> None:
    assert not_stored(question) is None


@pytest.mark.parametrize(
    ("question", "slowed", "periods"),
    [
        ("For how many seconds did CNC-03 run at reduced speed?", True, False),
        ("CNC 5 was throttled for a while. When was it back at full pace?", True, False),
        ("how long was CNC-01 crawling along at 70 percent before it stopped?", True, False),
        ("How long was the speed sensor on CONV-02 silent?", False, False),
        ("ROBOT-02: number of gaps in the supply of parts?", False, True),
        ("How often did CONV-02 run dry, counting each gap once?", False, True),
        ("For how many seconds was robot-02 blocked?", False, False),
        ("How many times was CNC-01 stopped?", False, False),
        ("How many alarms were raised?", False, False),
        ("How many robots are waiting for parts?", False, False),
    ],
)
def test_only_the_questions_that_need_them_get_the_two_extra_rules(
    question: str, slowed: bool, periods: bool
) -> None:
    """Every other question keeps its prompt, so nothing that worked can change by them."""
    assert asks_about_slowing(question.lower()) is slowed
    assert asks_for_separate_periods(question.lower()) is periods
    hints = cypher_hints(question)
    two = [for_the_machine(q, question) for q in (SLOWED_PERIOD, BACK_AT_FULL_SPEED)]
    assert all(q in hints for q in two) is slowed
    assert (for_the_machine(SEPARATE_PERIODS, question) in hints) is periods
    # This one says the opposite: count all matching records.
    assert not (periods and "one aggregate row" in hints)


def test_an_example_never_names_a_machine_that_wasnt_asked_about() -> None:
    """A model copied CNC-01 from the example, and gave its time for CNC-04."""
    hints = cypher_hints("For how many seconds did CNC-04 run at reduced speed?")
    assert SLOWED_PERIOD.replace("CNC-01", "CNC-04") in hints and SLOWED_PERIOD not in hints
    for question in ("How long did it run slowed?", "How long were CNC-02 and CNC-03 slowed?"):
        assert "'MACHINE-ID'" in cypher_hints(question)
