"""Execution accuracy: whether the rows of a generated query give the answer of a reference one.

A model names and orders its columns as it likes and may return more of them, so neither names
nor order count. What counts is that each expected column is held by its own actual column and
that, under that pairing, the rows are the expected rows: in sequence if the question asks for
an order, else as a multiset. `compare` returns None for a match, or a short reason.
"""

import math
from collections.abc import Callable, Iterator, Mapping, Sequence
from itertools import product
from typing import Any

# The properties that name a node: a node in a column matches an expected scalar through these.
IDENTIFYING = ("id", "name", "alert_id", "work_order_id", "command_id", "run_id")
RELATIVE_TOLERANCE = 1e-6
ABSOLUTE_TOLERANCE = 1e-9
PREVIEW = 3  # values shown of a column that nothing matches


class _Missing:
    def __repr__(self) -> str:
        return "<missing>"


MISSING = _Missing()  # a key that an actual row doesn't have


def compare(expected: list[list[Any]], actual: list[dict[str, Any]], ordered: bool) -> str | None:
    """None if `actual` (rows as factory.ai.cypher.jsonable gives them) holds `expected` (rows of
    values in the reference query's column order), else why not."""
    if len(actual) != len(expected):
        return _noting_nodes(f"{_count(len(actual), 'row')}, expected {len(expected)}", actual)
    if not expected:
        return None
    width = len(expected[0])
    if any(len(row) != width for row in expected):
        raise ValueError("the expected rows must all have the same number of values")
    keys = list(dict.fromkeys(key for row in actual for key in row))
    if len(keys) < width:
        return _noting_nodes(f"{_count(len(keys), 'column')}, expected {width}", actual)
    wanted = [[row[j] for row in expected] for j in range(width)]
    held = {key: [row.get(key, MISSING) for row in actual] for key in keys}
    candidates = [[key for key in keys if _same_bag(column, held[key])] for column in wanted]
    for j, found in enumerate(candidates):
        if not found:
            reason = f"no column holds the values of expected column {j + 1} {_preview(wanted[j])}"
            return _noting_nodes(reason, actual)
    order_only = False
    for mapping in _injective(candidates):
        if ordered and all(_same_row(e, a, mapping) for e, a in zip(expected, actual, strict=True)):
            return None
        if _same_rows(expected, actual, mapping):
            if not ordered:
                return None
            order_only = True
    if order_only:
        return "right rows, wrong order"
    reason = "each expected column has a match, but not in the same rows"
    return _noting_nodes(reason, actual)


def compare_parts(
    expected: list[list[Any]], parts: list[list[dict[str, Any]]], ordered: bool
) -> str | None:
    """`compare` for a question that the manager divided: `parts` has the rows of each query.

    The answer is right if one part alone holds the expected rows, if all the parts' rows
    together are those rows, or if they are after the single rows are joined to the others."""
    if len(parts) == 1:
        return compare(expected, parts[0], ordered)
    together = [row for rows in parts for row in rows]
    candidates = [*parts, together]
    if sum(len(rows) != 1 for rows in parts) <= 1:
        named = [
            [{f"{i}.{key}": value for key, value in row.items()} for row in rows]
            for i, rows in enumerate(parts, 1)
        ]
        candidates.append(
            [dict(kv for row in rows for kv in row.items()) for rows in product(*named)]
        )
    reasons = [compare(expected, rows, ordered) for rows in candidates]
    if None in reasons:
        return None
    return f"divided into {len(parts)} queries, and no combination fits; the last: {reasons[-1]}"


def same_value(expected: Any, actual: Any) -> bool:
    """One expected value against one actual value."""
    if _is_node(actual) and not _is_node(expected):
        if isinstance(expected, (list, tuple, dict)):
            return False
        properties = actual["properties"]
        return any(k in properties and same_value(expected, properties[k]) for k in IDENTIFYING)
    if isinstance(expected, bool) or isinstance(actual, bool):
        return isinstance(expected, bool) and isinstance(actual, bool) and expected == actual
    if isinstance(expected, (int, float)) and isinstance(actual, (int, float)):
        return math.isclose(
            expected, actual, rel_tol=RELATIVE_TOLERANCE, abs_tol=ABSOLUTE_TOLERANCE
        )
    if isinstance(expected, (list, tuple)) and isinstance(actual, (list, tuple)):
        return _same_bag(expected, actual)  # collect() and keys() have no defined order
    if isinstance(expected, Mapping) and isinstance(actual, Mapping):
        return set(expected) == set(actual) and all(
            same_value(expected[k], actual[k]) for k in expected
        )
    if isinstance(actual, _Missing):
        return False
    return type(expected) is type(actual) and bool(expected == actual)


def _same_row(expected: Sequence[Any], actual: Mapping[str, Any], mapping: Sequence[str]) -> bool:
    return all(
        same_value(value, actual.get(key, MISSING))
        for value, key in zip(expected, mapping, strict=True)
    )


def _same_rows(
    expected: Sequence[Sequence[Any]], actual: Sequence[Mapping[str, Any]], mapping: Sequence[str]
) -> bool:
    """As multisets of rows."""
    return _matched(expected, actual, lambda e, a: _same_row(e, a, mapping))


def _same_bag(expected: Sequence[Any], actual: Sequence[Any]) -> bool:
    return len(expected) == len(actual) and _matched(expected, actual, same_value)


def _matched[E, A](
    expected: Sequence[E], actual: Sequence[A], same: Callable[[E, A], bool]
) -> bool:
    """Whether every expected item pairs with its own actual item: a bipartite matching, since
    with a tolerance or with nodes, equality isn't transitive and sorting can't be trusted."""
    if len(expected) != len(actual):
        return False
    options = [[j for j, a in enumerate(actual) if same(e, a)] for e in expected]
    partner: dict[int, int] = {}  # actual index → expected index

    def place(i: int, seen: set[int]) -> bool:
        for j in options[i]:
            if j in seen:
                continue
            seen.add(j)
            if j not in partner or place(partner[j], seen):
                partner[j] = i
                return True
        return False

    return all(place(i, set()) for i in range(len(expected)))


def _injective(candidates: Sequence[Sequence[str]]) -> Iterator[list[str]]:
    """Every way to give each expected column its own actual key, from its candidates."""

    def extend(chosen: list[str]) -> Iterator[list[str]]:
        if len(chosen) == len(candidates):
            yield list(chosen)
            return
        for key in candidates[len(chosen)]:
            if key not in chosen:
                yield from extend([*chosen, key])

    yield from extend([])


def _is_node(value: Any) -> bool:
    return isinstance(value, Mapping) and "labels" in value and "properties" in value


def _holds_node(value: Any) -> bool:
    if isinstance(value, (list, tuple)):
        return any(_holds_node(v) for v in value)
    return _is_node(value)


def _noting_nodes(reason: str, actual: Sequence[Mapping[str, Any]]) -> str:
    keys = [k for k in dict.fromkeys(k for row in actual for k in row) if _column_nodes(k, actual)]
    if not keys:
        return reason
    names = ", ".join(repr(k) for k in keys)
    return f"{reason}; whole nodes were returned in {names}, matched only by their id or name"


def _column_nodes(key: str, actual: Sequence[Mapping[str, Any]]) -> bool:
    return any(_holds_node(row.get(key)) for row in actual)


def _preview(values: Sequence[Any]) -> str:
    shown = [_short(v) for v in values[:PREVIEW]]
    return "[" + ", ".join(shown + (["..."] if len(values) > PREVIEW else [])) + "]"


def _short(value: Any) -> str:
    text = repr(value)
    return text if len(text) <= 40 else text[:37] + "..."


def _count(n: int, noun: str) -> str:
    return f"{n} {noun}" if n == 1 else f"{n} {noun}s"
