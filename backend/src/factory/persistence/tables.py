"""Tables. Every change needs a migration in `migrations/versions/`; a test compares the two.

Rows that belong to a run are deleted with it. Simulated times are seconds since its start.
"""

from sqlalchemy import (
    BigInteger,
    Boolean,
    Column,
    DateTime,
    Double,
    ForeignKey,
    Identity,
    Index,
    Integer,
    MetaData,
    String,
    Table,
    Text,
    UniqueConstraint,
    Uuid,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB

metadata = MetaData(
    naming_convention={
        "ix": "ix_%(table_name)s_%(column_0_N_name)s",
        "uq": "uq_%(table_name)s_%(column_0_N_name)s",
        "fk": "fk_%(table_name)s_%(referred_table_name)s",
        "pk": "pk_%(table_name)s",
    }
)


def _run_id(primary_key: bool = True) -> Column[str]:
    return Column(
        "run_id",
        Uuid(as_uuid=False),
        ForeignKey("runs.run_id", ondelete="CASCADE"),
        primary_key=primary_key,
        nullable=False,
    )


runs = Table(
    "runs",
    metadata,
    Column("run_id", Uuid(as_uuid=False), primary_key=True),
    Column("scenario_id", String(64), nullable=False),
    Column("seed", BigInteger, nullable=False),
    Column("config_version", String(64), nullable=False),
    Column("status", String(16), nullable=False),  # RUNNING, ENDED, INTERRUPTED, FAILED
    Column("end_reason", Text),
    Column("started_at", DateTime(timezone=True), nullable=False),
    Column("ended_at", DateTime(timezone=True)),
    Column("last_sequence", BigInteger, nullable=False, server_default=text("0")),
    Column("simulated_time", Double, nullable=False, server_default=text("0")),
    Column("summary", JSONB, nullable=False, server_default=text("'{}'::jsonb")),
)
Index("ix_runs_started_at", runs.c.started_at)
# At most one run can be active, whatever the backends do.
Index("uq_runs_active", runs.c.status, unique=True, postgresql_where=text("status = 'RUNNING'"))

readings = Table(
    "readings",
    metadata,
    _run_id(),
    Column("sensor_id", String(64), primary_key=True),
    Column("sequence", BigInteger, primary_key=True),
    Column("simulated_time", Double, nullable=False),
    Column("value", Double),
    Column("quality", String(16), nullable=False),
    Column("sampled_at", Double),
    Column("expected", Double),  # the twin's model, not a measurement
)
Index("ix_readings_run_sequence", readings.c.run_id, readings.c.sequence)

asset_states = Table(
    "asset_states",
    metadata,
    _run_id(),
    Column("asset_id", String(64), primary_key=True),
    Column("sequence", BigInteger, primary_key=True),
    Column("simulated_time", Double, nullable=False),
    Column("operating_state", String(16), nullable=False),
    Column("health", String(16), nullable=False),
    Column("speed_setpoint_ratio", Double, nullable=False),
    Column("speed_actual_ratio", Double),
    Column("load", Double, nullable=False),
    Column("power_w", Double, nullable=False),
    Column("coolant_boost", Double),
    Column("downtime_s", Double, nullable=False),
    Column("energy_kwh", Double, nullable=False),
)
Index("ix_asset_states_run_sequence", asset_states.c.run_id, asset_states.c.sequence)

snapshots = Table(
    "snapshots",
    metadata,
    _run_id(),
    Column("sequence", BigInteger, primary_key=True),
    Column("simulated_time", Double, nullable=False),
    Column("snapshot", JSONB, nullable=False),
)

events = Table(
    "events",
    metadata,
    Column("event_id", Uuid(as_uuid=False), primary_key=True),
    _run_id(primary_key=False),
    Column("sequence", BigInteger, nullable=False),
    Column("index", Integer, nullable=False),
    Column("simulated_time", Double, nullable=False),
    Column("recorded_at", DateTime(timezone=True), nullable=False),
    Column("asset_id", String(64), nullable=False),
    Column("event_type", String(64), nullable=False),
    Column("correlation_id", String(64)),
    Column("summary", Text, nullable=False),
    Column("payload", JSONB, nullable=False),
    UniqueConstraint("run_id", "sequence", "index"),
)
Index("ix_events_run_asset", events.c.run_id, events.c.asset_id, events.c.sequence)

commands = Table(
    "commands",
    metadata,
    _run_id(),
    Column("command_id", String(64), primary_key=True),
    Column("origin", String(16), nullable=False),
    Column("action", String(64), nullable=False),
    Column("asset_id", String(64)),
    Column("parameters", JSONB, nullable=False),
    Column("status", String(16), nullable=False),
    Column("reason", Text),
    Column("sequence", BigInteger, nullable=False),
    Column("simulated_time", Double, nullable=False),
)
Index("ix_commands_run_sequence", commands.c.run_id, commands.c.sequence)
Index("ix_commands_command_id", commands.c.command_id)

work_orders = Table(
    "work_orders",
    metadata,
    _run_id(),
    Column("work_order_id", String(64), primary_key=True),
    Column("episode_id", String(64), nullable=False),
    Column("asset_id", String(64), nullable=False),
    Column("priority", String(16), nullable=False),
    Column("status", String(16), nullable=False),
    Column("required_skill", String(64), nullable=False),
    Column("reason", Text, nullable=False),
    Column("suspected_cause", String(64)),
    Column("confirmed_causes", JSONB, nullable=False),
    Column("repaired_causes", JSONB, nullable=False),
    Column("engineer_id", String(64)),
    Column("created_at", Double, nullable=False),
    Column("updated_at", Double, nullable=False),
    Column("sequence", BigInteger, nullable=False),  # of the latest change
)

graph_outbox = Table(
    "graph_outbox",
    metadata,
    Column("outbox_id", BigInteger, Identity(always=True), primary_key=True),
    _run_id(primary_key=False),
    Column("sequence", BigInteger, nullable=False),
    Column("payload", JSONB, nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
    Column("projected_at", DateTime(timezone=True)),
)
Index(
    "ix_graph_outbox_pending",
    graph_outbox.c.outbox_id,
    postgresql_where=text("projected_at IS NULL"),
)

# One row. Lets the projector notice a graph that was filled from another database.
store_identity = Table(
    "store_identity",
    metadata,
    Column("only_row", Boolean, primary_key=True, server_default=text("true")),
    Column(
        "store_id", Uuid(as_uuid=False), nullable=False, server_default=text("gen_random_uuid()")
    ),
)
