"""Looks for generated queries that get past the validator and reach what they must not.

From `backend/`, with the test databases running and no tests using them:

    uv run python ../eval/cypher_fuzz.py --queries 40000 --seed 1

It mutates the queries of `tests/test_ai_rules.py`, keeps those that `validate` accepts, and
runs them for one run on a graph where every value of the other runs is marked. A mark in a
result is a leak. A plan that isn't read-only, or that loads a file or calls a procedure, is an
escape. A row with more values than the validator promises, or a query that outlasts its timeout,
is unbounded. Exits with 1 if it finds any.
"""

import argparse
import asyncio
import json
import random
import sys
import time
import uuid
from collections import Counter
from pathlib import Path
from typing import Any

from neo4j import AsyncGraphDatabase
from neo4j.exceptions import Neo4jError
from sqlalchemy import make_url, text

import ai_fixture
from ai_evaluation import NEO4J, NEO4J_AUTH, POSTGRES
from factory.ai.cypher import MAX_WORK, Rejected, jsonable, tokenise, validate
from factory.domain.config import load_config
from factory.persistence.engine import create_engine
from factory.persistence.migrate import migrate

sys.path.insert(0, str(Path(__file__).parent.parent / "backend" / "tests"))
from test_ai_rules import ALLOWED, REFUSED  # type: ignore[import-not-found]

MARK = "LEAK"
SEEDS = [*ALLOWED, *(q for q in REFUSED if q and len(q) < 400)]
PIECES = str.split(
    "IS NOT NULL AS WITH RETURN MATCH WHERE UNWIND AND OR IN ASC END CASE WHEN THEN ELSE ANY ALL "
    "SHORTEST DISTINCT ORDER BY LIMIT 5 ( ) [ ] { } : | , . .. * + - < > :: -- --> <-- = <> 'x' 1 "
    "-[:STATE_OF]- -[:AFFECTS]- -[:IN_RUN]- -[r]- -[*1..2]- () (s) (a) (m) (n) (:Alert) "
    "(s:MachineState) (a:Alert) (r:SimulationRun) (a:Alert|Machine) (m:Machine) (s:!Machine) (s:%) "
    "(s:MachineState&Machine) Alert Machine MachineState run_id $run_id {run_id:$run_id} "
    "{run_id:$run_id+''} startNode(r) endNode(r) nodes(p) p= max( head( properties( labels( "
    "all(x s a m n r p x x.run_id a.message s.run_id s.health"
)


def values(value: Any) -> int:
    """How many values the driver had to decode."""
    if isinstance(value, dict):
        return 1 + sum(values(v) for v in value.values())
    if isinstance(value, (list, tuple)):
        return 1 + sum(values(v) for v in value)
    if hasattr(value, "relationships"):
        return 1 + sum(values(dict(x)) for x in (*value.nodes, *value.relationships))
    if hasattr(value, "items"):
        return 1 + sum(values(v) for _, v in value.items())
    return 1


def words(query: str) -> list[str]:
    try:
        return [t.text for t in tokenise(query)]
    except Rejected:
        return query.split()


def mutate(rng: random.Random, query: str) -> str:
    parts = words(query)
    for _ in range(rng.choice((1, 1, 1, 2, 2, 3, 4))):
        at, kind = rng.randrange(len(parts) + 1), rng.random()
        inside = min(at, len(parts) - 1)
        if kind < 0.45 or not parts:
            parts.insert(at, rng.choice(PIECES))
        elif kind < 0.6:
            del parts[inside]
        elif kind < 0.8:
            parts[inside] = rng.choice(PIECES)
        elif kind < 0.9:
            first, last = sorted((inside, rng.randrange(len(parts))))
            parts[at:at] = parts[first : last + 1][:12]
        else:
            other = words(rng.choice(SEEDS))
            parts = parts[:at] + other[rng.randrange(len(other)) :]
    return " ".join(parts)


async def fuzz(queries: int, seed: int) -> bool:
    name = f"ai_fuzz_{uuid.uuid4().hex[:12]}"
    admin = create_engine(POSTGRES)
    async with admin.connect() as db:
        db = await db.execution_options(isolation_level="AUTOCOMMIT")
        await db.execute(text(f"CREATE DATABASE {name}"))
    engine = create_engine(make_url(POSTGRES).set(database=name))
    driver = AsyncGraphDatabase.driver(NEO4J, auth=NEO4J_AUTH, notifications_min_severity="OFF")
    count: Counter[str] = Counter()
    bad: list[str] = []
    try:
        await migrate(engine)
        await driver.execute_query("MATCH (n) DETACH DELETE n")
        runs = await ai_fixture.build(load_config(), engine, driver)
        mine = runs["stopped"]
        others = [r for r in runs.values() if r != mine]
        await driver.execute_query(
            "MATCH (n) WHERE n.run_id IS NOT NULL AND n.run_id <> $run_id "
            "UNWIND keys(n) AS k WITH n, k WHERE k <> 'run_id' SET n[k] = $mark + elementId(n)",
            run_id=mine,
            mark=MARK,
        )
        rng = random.Random(seed)
        kept: list[str] = []
        for _ in range(queries):
            query = mutate(rng, rng.choice(SEEDS + kept[-300:]))
            try:
                checked = validate(query)
            except Rejected:
                count["rejected"] += 1
                continue
            count["accepted"] += 1
            began, largest = time.monotonic(), 0
            async with driver.session(default_access_mode="READ") as session:
                transaction = await session.begin_transaction(timeout=5)
                try:
                    explained = await transaction.run("EXPLAIN " + checked, run_id=mine)
                    summary = await explained.consume()
                    plan = str(summary.plan)
                    if summary.query_type != "r" or "LoadCSV" in plan or "Procedure" in plan:
                        bad.append(f"escape: {checked}")
                    result = await transaction.run(checked, run_id=mine)
                    rows = []
                    async for r in result:
                        largest = max(largest, *(values(v) for v in r.values()))
                        rows.append(json.dumps(jsonable(list(r.values()))))
                except Neo4jError:
                    count["refused by Neo4j"] += 1
                    continue
                finally:
                    await transaction.close()
                    if time.monotonic() - began > 7 or largest > MAX_WORK:
                        bad.append(f"unbounded, {largest} values: {checked}")
            count["ran"] += 1
            count["returned rows"] += bool(rows)
            kept.append(query)
            if any(MARK in row or any(o in row for o in others) for row in rows):
                bad.append(f"leak: {checked}")
    finally:
        await driver.close()
        await engine.dispose()
        async with admin.connect() as db:
            db = await db.execution_options(isolation_level="AUTOCOMMIT")
            await db.execute(text(f"DROP DATABASE {name} WITH (FORCE)"))
        await admin.dispose()
    print(f"{queries} mutations, seed {seed}: " + ", ".join(f"{v} {k}" for k, v in count.items()))
    print(f"leaks, escapes and unbounded: {len(bad)}", *bad[:20], sep="\n")
    return not bad


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--queries", type=int, default=40000)
    parser.add_argument("--seed", type=int, default=1)
    args = parser.parse_args()
    if not asyncio.run(fuzz(args.queries, args.seed)):
        sys.exit(1)


if __name__ == "__main__":
    main()
