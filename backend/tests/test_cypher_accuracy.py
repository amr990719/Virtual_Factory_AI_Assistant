"""The execution-accuracy grader for generated queries: eval/cypher_accuracy.py."""

from typing import Any

import pytest

from cypher_accuracy import compare, compare_parts, same_value


def node(label: str, **properties: Any) -> dict[str, Any]:
    """As factory.ai.cypher.jsonable returns a node."""
    return {"labels": [label], "properties": properties}


MACHINES = [["CNC-01", 3], ["CNC-02", 0], ["CONV-01", 1]]


def test_the_same_rows_match() -> None:
    actual = [
        {"machine": "CNC-01", "n": 3},
        {"machine": "CNC-02", "n": 0},
        {"machine": "CONV-01", "n": 1},
    ]
    assert compare(MACHINES, actual, ordered=True) is None
    assert compare(MACHINES, actual, ordered=False) is None


def test_names_order_and_extra_columns_of_the_actual_rows_dont_count() -> None:
    actual = [
        {"alerts": 1, "area": "Transfer", "asset": "CONV-01"},
        {"alerts": 3, "area": "Machining", "asset": "CNC-01"},
        {"alerts": 0, "area": "Machining", "asset": "CNC-02"},
    ]
    assert compare(MACHINES, actual, ordered=False) is None


def test_a_different_number_of_rows_is_named() -> None:
    actual = [{"m": "CNC-01", "n": 3}, {"m": "CNC-02", "n": 0}]
    assert compare(MACHINES, actual, ordered=False) == "2 rows, expected 3"
    assert compare([], [{"m": "CNC-01"}], ordered=False) == "1 row, expected 0"
    assert compare([], [], ordered=True) is None


def test_too_few_columns() -> None:
    actual = [{"m": "CNC-01"}, {"m": "CNC-02"}, {"m": "CONV-01"}]
    assert compare(MACHINES, actual, ordered=False) == "1 column, expected 2"


def test_a_column_that_nothing_holds_is_shown() -> None:
    actual = [{"m": "CNC-01", "n": 3}, {"m": "CNC-02", "n": 0}, {"m": "CONV-01", "n": 2}]
    assert compare(MACHINES, actual, ordered=False) == (
        "no column holds the values of expected column 2 [3, 0, 1]"
    )
    long = [[f"M-{i}"] for i in range(5)]
    reason = compare(long, [{"m": f"X-{i}"} for i in range(5)], ordered=False)
    assert reason == "no column holds the values of expected column 1 ['M-0', 'M-1', 'M-2', ...]"


def test_the_order_counts_only_when_asked_for() -> None:
    actual = [{"m": "CONV-01", "n": 1}, {"m": "CNC-01", "n": 3}, {"m": "CNC-02", "n": 0}]
    assert compare(MACHINES, actual, ordered=False) is None
    assert compare(MACHINES, actual, ordered=True) == "right rows, wrong order"


def test_columns_must_match_together_in_the_same_rows() -> None:
    # Each column alone has the right values, but the pairs are wrong.
    actual = [{"m": "CNC-01", "n": 0}, {"m": "CNC-02", "n": 3}, {"m": "CONV-01", "n": 1}]
    assert compare(MACHINES, actual, ordered=False) == (
        "each expected column has a match, but not in the same rows"
    )


def test_one_actual_column_cant_stand_for_two_expected_ones() -> None:
    expected = [["CNC-01", "CNC-01"]]
    assert compare(expected, [{"a": "CNC-01", "b": "CNC-02"}], ordered=False) == (
        "each expected column has a match, but not in the same rows"
    )
    assert compare(expected, [{"a": "CNC-01", "b": "CNC-01"}], ordered=False) is None


def test_numbers_compare_with_a_small_tolerance() -> None:
    assert compare([[3]], [{"n": 3.0}], ordered=True) is None
    assert compare([[0.3]], [{"x": 0.1 + 0.2}], ordered=True) is None
    assert compare([[95.0]], [{"x": 95.0000001}], ordered=True) is None
    assert compare([[3.0]], [{"x": 3.1}], ordered=True) is not None
    assert compare([[96.3]], [{"x": 96.25}], ordered=True) is not None  # rounding is a change


def test_types_are_not_mixed() -> None:
    assert not same_value(True, 1)
    assert not same_value(1, True)
    assert not same_value("3", 3)
    assert same_value(None, None)
    assert not same_value(None, 0)
    assert same_value(False, False)


def test_lists_are_multisets() -> None:
    expected = [["Ahmed", ["cnc", "cooling", "spindle"]]]
    assert compare(expected, [{"n": "Ahmed", "s": ["spindle", "cnc", "cooling"]}], True) is None
    assert compare(expected, [{"n": "Ahmed", "s": ["cnc", "cooling"]}], True) is not None
    assert not same_value(["a"], ["a", "a"])
    assert same_value([1, 2.0], [2, 1])


def test_a_node_matches_by_what_identifies_it() -> None:
    expected = [["CNC-01"], ["CNC-02"]]
    nodes = [{"m": node("Machine", id="CNC-01", type="CNC")}, {"m": node("Machine", id="CNC-02")}]
    assert compare(expected, nodes, ordered=True) is None
    alerts = [{"a": node("Alert", run_id="r", alert_id="AL-0001", severity="WARNING")}]
    assert compare([["AL-0001"]], alerts, ordered=True) is None
    # Any other property of the node doesn't count, and the reason says that nodes came back.
    reason = compare([["WARNING"]], alerts, ordered=True)
    assert reason is not None
    assert reason.startswith("no column holds the values of expected column 1 ['WARNING']")
    assert "whole nodes were returned in 'a'" in reason


def test_nodes_are_named_in_any_failure() -> None:
    reason = compare([["CNC-01"], ["CNC-02"]], [{"m": node("Machine", id="CNC-01")}], True)
    assert (
        reason
        == "1 row, expected 2; whole nodes were returned in 'm', matched only by their id or name"
    )


def test_a_node_in_a_list_and_a_map() -> None:
    assert same_value(
        ["CNC-01", "CNC-02"], [node("Machine", id="CNC-02"), node("Machine", id="CNC-01")]
    )
    assert same_value({"a": 1, "b": [2, 3]}, {"b": [3, 2], "a": 1.0})
    assert not same_value({"a": 1}, {"a": 1, "b": 2})
    assert not same_value(["CNC-01"], node("Machine", id="CNC-01"))


def test_a_row_without_a_key_doesnt_match() -> None:
    actual = [{"m": "CNC-01", "n": 3}, {"m": "CNC-02"}, {"m": "CONV-01", "n": 1}]
    assert compare(MACHINES, actual, ordered=False) == (
        "no column holds the values of expected column 2 [3, 0, 1]"
    )


def test_duplicates_count() -> None:
    expected = [["CNC-01"], ["CNC-01"], ["CNC-02"]]
    assert compare(expected, [{"m": "CNC-01"}, {"m": "CNC-02"}, {"m": "CNC-02"}], False) is not None
    assert compare(expected, [{"m": "CNC-02"}, {"m": "CNC-01"}, {"m": "CNC-01"}], False) is None


def test_expected_rows_of_different_widths_are_a_mistake() -> None:
    with pytest.raises(ValueError):
        compare([["a"], ["a", 1]], [{"x": "a"}, {"x": "a"}], ordered=False)


def test_a_divided_question_needs_all_of_its_facts() -> None:
    expected = [["CNC-01", 97.0, "Omar"]]
    machine = [{"machine": "CNC-01", "downtime_s": 97.0}]
    assert compare_parts(expected, [machine, [{"engineer": "Omar"}]], False) is None
    assert compare_parts(expected, [machine, [{"engineer": "Sara"}]], False) is not None
    assert compare_parts(expected, [machine, []], False) is not None
    assert compare_parts(expected, [[{"a": "CNC-01", "b": 97.0, "c": "Omar"}], []], False) is None


def test_the_rows_of_a_divided_question_may_be_apart() -> None:
    parts = [[{"machine": m, "n": n}] for m, n in MACHINES]
    assert compare_parts(MACHINES, parts, False) is None
    assert compare_parts(MACHINES, parts[:2], False) is not None
    with_total = [[*row, 4] for row in MACHINES]
    rows = [{"machine": m, "n": n} for m, n in MACHINES]
    assert compare_parts(with_total, [rows, [{"n": 4}]], False) is None
    assert compare_parts(with_total, [rows, [{"n": 5}]], False) is not None
