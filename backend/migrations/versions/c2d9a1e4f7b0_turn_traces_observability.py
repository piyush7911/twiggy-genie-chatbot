"""Add turn_traces observability and feedback table

Revision ID: c2d9a1e4f7b0
Revises: 717d52ec4fb3
Create Date: 2026-12-23 16:40:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "c2d9a1e4f7b0"
down_revision: str | Sequence[str] | None = "717d52ec4fb3"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "turn_traces",
        sa.Column("id", sa.String(), nullable=False),
        sa.Column("owner", sa.String(), nullable=False),
        sa.Column("thread", sa.String(), nullable=False),
        sa.Column("turn_id", sa.String(), nullable=False),
        sa.Column("created", sa.DateTime(timezone=True), nullable=False),
        sa.Column("latency_ms", sa.Integer(), nullable=False),
        sa.Column("llm_calls", sa.Integer(), nullable=False),
        sa.Column("prompt_tokens", sa.Integer(), nullable=False),
        sa.Column("completion_tokens", sa.Integer(), nullable=False),
        sa.Column("cost_usd", sa.Float(), nullable=False),
        sa.Column("tool_failures", sa.Integer(), nullable=False),
        sa.Column("cutoff_hit", sa.Boolean(), nullable=False),
        sa.Column("feedback", sa.String(), nullable=True),
        sa.Column("data", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.ForeignKeyConstraint(["owner"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("turn_id"),
    )
    op.create_index("ix_turn_traces_owner", "turn_traces", ["owner"])
    op.create_index("ix_turn_traces_thread", "turn_traces", ["thread"])
    op.create_index("ix_turn_traces_created", "turn_traces", ["created"])


def downgrade() -> None:
    op.drop_index("ix_turn_traces_created", table_name="turn_traces")
    op.drop_index("ix_turn_traces_thread", table_name="turn_traces")
    op.drop_index("ix_turn_traces_owner", table_name="turn_traces")
    op.drop_table("turn_traces")
