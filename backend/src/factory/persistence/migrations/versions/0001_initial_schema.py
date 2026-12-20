"""initial schema"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


# Each time a monitoring rule triggered or cleared. The event is the record; this is how to read it.
RULE_EVALUATIONS = """
CREATE VIEW rule_evaluations AS
SELECT run_id, sequence, "index", simulated_time, asset_id,
       correlation_id AS episode_id,
       payload ->> 'rule_id' AS rule_id,
       (payload ->> 'triggered')::boolean AS triggered,
       (payload ->> 'value')::double precision AS value,
       (payload ->> 'threshold')::double precision AS threshold,
       (payload ->> 'held_s')::double precision AS held_s,
       payload -> 'sensor_ids' AS sensor_ids
FROM events
WHERE event_type = 'RuleEvaluated'
"""


def upgrade() -> None:
    op.create_table(
        "runs",
        sa.Column("run_id", sa.Uuid(as_uuid=False), nullable=False),
        sa.Column("scenario_id", sa.String(length=64), nullable=False),
        sa.Column("seed", sa.BigInteger(), nullable=False),
        sa.Column("config_version", sa.String(length=64), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("end_reason", sa.Text(), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ended_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_sequence", sa.BigInteger(), server_default=sa.text("0"), nullable=False),
        sa.Column("simulated_time", sa.Double(), server_default=sa.text("0"), nullable=False),
        sa.Column(
            "summary",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("run_id", name=op.f("pk_runs")),
    )
    op.create_index("ix_runs_started_at", "runs", ["started_at"], unique=False)
    op.create_index(
        "uq_runs_active",
        "runs",
        ["status"],
        unique=True,
        postgresql_where=sa.text("status = 'RUNNING'"),
    )
    op.create_table(
        "store_identity",
        sa.Column("only_row", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column(
            "store_id",
            sa.Uuid(as_uuid=False),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("only_row", name=op.f("pk_store_identity")),
    )
    op.create_table(
        "asset_states",
        sa.Column("run_id", sa.Uuid(as_uuid=False), nullable=False),
        sa.Column("asset_id", sa.String(length=64), nullable=False),
        sa.Column("sequence", sa.BigInteger(), nullable=False),
        sa.Column("simulated_time", sa.Double(), nullable=False),
        sa.Column("operating_state", sa.String(length=16), nullable=False),
        sa.Column("health", sa.String(length=16), nullable=False),
        sa.Column("speed_setpoint_ratio", sa.Double(), nullable=False),
        sa.Column("speed_actual_ratio", sa.Double(), nullable=True),
        sa.Column("load", sa.Double(), nullable=False),
        sa.Column("power_w", sa.Double(), nullable=False),
        sa.Column("coolant_boost", sa.Double(), nullable=True),
        sa.Column("downtime_s", sa.Double(), nullable=False),
        sa.Column("energy_kwh", sa.Double(), nullable=False),
        sa.ForeignKeyConstraint(
            ["run_id"], ["runs.run_id"], name=op.f("fk_asset_states_runs"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("run_id", "asset_id", "sequence", name=op.f("pk_asset_states")),
    )
    op.create_table(
        "commands",
        sa.Column("run_id", sa.Uuid(as_uuid=False), nullable=False),
        sa.Column("command_id", sa.String(length=64), nullable=False),
        sa.Column("origin", sa.String(length=16), nullable=False),
        sa.Column("action", sa.String(length=64), nullable=False),
        sa.Column("asset_id", sa.String(length=64), nullable=True),
        sa.Column("parameters", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("sequence", sa.BigInteger(), nullable=False),
        sa.Column("simulated_time", sa.Double(), nullable=False),
        sa.ForeignKeyConstraint(
            ["run_id"], ["runs.run_id"], name=op.f("fk_commands_runs"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("run_id", "command_id", name=op.f("pk_commands")),
    )
    op.create_index("ix_commands_command_id", "commands", ["command_id"], unique=False)
    op.create_index("ix_commands_run_sequence", "commands", ["run_id", "sequence"], unique=False)
    op.create_table(
        "events",
        sa.Column("event_id", sa.Uuid(as_uuid=False), nullable=False),
        sa.Column("run_id", sa.Uuid(as_uuid=False), nullable=False),
        sa.Column("sequence", sa.BigInteger(), nullable=False),
        sa.Column("index", sa.Integer(), nullable=False),
        sa.Column("simulated_time", sa.Double(), nullable=False),
        sa.Column("recorded_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("asset_id", sa.String(length=64), nullable=False),
        sa.Column("event_type", sa.String(length=64), nullable=False),
        sa.Column("correlation_id", sa.String(length=64), nullable=True),
        sa.Column("summary", sa.Text(), nullable=False),
        sa.Column("payload", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.ForeignKeyConstraint(
            ["run_id"], ["runs.run_id"], name=op.f("fk_events_runs"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("event_id", name=op.f("pk_events")),
        sa.UniqueConstraint(
            "run_id", "sequence", "index", name=op.f("uq_events_run_id_sequence_index")
        ),
    )
    op.create_index(
        "ix_events_run_asset", "events", ["run_id", "asset_id", "sequence"], unique=False
    )
    op.create_table(
        "graph_outbox",
        sa.Column("outbox_id", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        sa.Column("run_id", sa.Uuid(as_uuid=False), nullable=False),
        sa.Column("sequence", sa.BigInteger(), nullable=False),
        sa.Column("payload", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("projected_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(
            ["run_id"], ["runs.run_id"], name=op.f("fk_graph_outbox_runs"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("outbox_id", name=op.f("pk_graph_outbox")),
    )
    op.create_index(
        "ix_graph_outbox_pending",
        "graph_outbox",
        ["outbox_id"],
        unique=False,
        postgresql_where=sa.text("projected_at IS NULL"),
    )
    op.create_table(
        "readings",
        sa.Column("run_id", sa.Uuid(as_uuid=False), nullable=False),
        sa.Column("sensor_id", sa.String(length=64), nullable=False),
        sa.Column("sequence", sa.BigInteger(), nullable=False),
        sa.Column("simulated_time", sa.Double(), nullable=False),
        sa.Column("value", sa.Double(), nullable=True),
        sa.Column("quality", sa.String(length=16), nullable=False),
        sa.Column("sampled_at", sa.Double(), nullable=True),
        sa.Column("expected", sa.Double(), nullable=True),
        sa.ForeignKeyConstraint(
            ["run_id"], ["runs.run_id"], name=op.f("fk_readings_runs"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("run_id", "sensor_id", "sequence", name=op.f("pk_readings")),
    )
    op.create_table(
        "snapshots",
        sa.Column("run_id", sa.Uuid(as_uuid=False), nullable=False),
        sa.Column("sequence", sa.BigInteger(), nullable=False),
        sa.Column("simulated_time", sa.Double(), nullable=False),
        sa.Column("snapshot", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.ForeignKeyConstraint(
            ["run_id"], ["runs.run_id"], name=op.f("fk_snapshots_runs"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("run_id", "sequence", name=op.f("pk_snapshots")),
    )
    op.create_table(
        "work_orders",
        sa.Column("run_id", sa.Uuid(as_uuid=False), nullable=False),
        sa.Column("work_order_id", sa.String(length=64), nullable=False),
        sa.Column("episode_id", sa.String(length=64), nullable=False),
        sa.Column("asset_id", sa.String(length=64), nullable=False),
        sa.Column("priority", sa.String(length=16), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("required_skill", sa.String(length=64), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("suspected_cause", sa.String(length=64), nullable=True),
        sa.Column("confirmed_causes", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("repaired_causes", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("engineer_id", sa.String(length=64), nullable=True),
        sa.Column("created_at", sa.Double(), nullable=False),
        sa.Column("updated_at", sa.Double(), nullable=False),
        sa.Column("sequence", sa.BigInteger(), nullable=False),
        sa.ForeignKeyConstraint(
            ["run_id"], ["runs.run_id"], name=op.f("fk_work_orders_runs"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("run_id", "work_order_id", name=op.f("pk_work_orders")),
    )
    op.execute("INSERT INTO store_identity DEFAULT VALUES")
    op.execute(RULE_EVALUATIONS)


def downgrade() -> None:
    op.execute("DROP VIEW rule_evaluations")
    op.drop_table("work_orders")
    op.drop_table("snapshots")
    op.drop_table("readings")
    op.drop_index(
        "ix_graph_outbox_pending",
        table_name="graph_outbox",
        postgresql_where=sa.text("projected_at IS NULL"),
    )
    op.drop_table("graph_outbox")
    op.drop_index("ix_events_run_asset", table_name="events")
    op.drop_table("events")
    op.drop_index("ix_commands_run_sequence", table_name="commands")
    op.drop_index("ix_commands_command_id", table_name="commands")
    op.drop_table("commands")
    op.drop_table("asset_states")
    op.drop_table("store_identity")
    op.drop_index(
        "uq_runs_active", table_name="runs", postgresql_where=sa.text("status = 'RUNNING'")
    )
    op.drop_index("ix_runs_started_at", table_name="runs")
    op.drop_table("runs")
