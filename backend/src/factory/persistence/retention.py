"""Deletes old raw telemetry: readings, asset states and snapshots.

Runs with their summaries, events, commands, work orders and the outbox are kept for good.
"""

from sqlalchemy import delete, func, select, text
from sqlalchemy.ext.asyncio import AsyncEngine

from . import tables as t
from .engine import transaction
from .projection import PROJECTION_LOCK

RAW = (t.readings, t.asset_states, t.snapshots)
STEPS_AT_ONCE = 2000  # keeps each transaction short


async def prune_telemetry(engine: AsyncEngine, keep_runs: int, keep_steps: int) -> int:
    """Keep the last `keep_steps` of the newest `keep_runs`. Returns the number of rows deleted."""
    async with transaction(engine) as db:
        newest = select(t.runs.c.run_id, t.runs.c.last_sequence)
        runs = (await db.execute(newest.order_by(t.runs.c.started_at.desc()))).all()
    deleted = 0
    for position, run in enumerate(runs):
        cutoff = run.last_sequence - (keep_steps if position < keep_runs else 0)
        for table in RAW:
            while cutoff > 0:
                async with transaction(engine) as db:
                    # Projection reads a step range and its retention bounds under the same lock.
                    # This keeps a range from disappearing halfway through that read.
                    await db.execute(
                        text("SELECT pg_advisory_xact_lock(:key)"), {"key": PROJECTION_LOCK}
                    )
                    own = table.c.run_id == run.run_id
                    first = await db.scalar(select(func.min(table.c.sequence)).where(own))
                    if first is None or first > cutoff:
                        break
                    last = min(cutoff, first + STEPS_AT_ONCE - 1)
                    result = await db.execute(delete(table).where(own, table.c.sequence <= last))
                    deleted += result.rowcount
    return deleted
