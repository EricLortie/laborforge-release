"""add_provider_call_attempts

Revision ID: 6ee31601a693
Revises: de506ab6f80a
Create Date: 2026-05-01 19:44:11.245737

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "6ee31601a693"
down_revision: Union[str, Sequence[str], None] = "de506ab6f80a"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "provider_call_attempts",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("provider", sa.String(length=100), nullable=False),
        sa.Column("model_name", sa.String(length=255), nullable=False),
        sa.Column("modality", sa.String(length=50), nullable=False),
        sa.Column("operation", sa.String(length=120), nullable=True),
        sa.Column("ecosystem_id", sa.Integer(), nullable=False),
        sa.Column("agent_id", sa.Integer(), nullable=True),
        sa.Column("conversation_id", sa.Integer(), nullable=True),
        sa.Column("workflow_execution_id", sa.Integer(), nullable=True),
        sa.Column("message_id", sa.Integer(), nullable=True),
        sa.Column("skill_execution_id", sa.Integer(), nullable=True),
        sa.Column("idempotency_key", sa.String(length=512), nullable=True),
        sa.Column("request_id", sa.String(length=255), nullable=True),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("latency_ms", sa.Numeric(precision=12, scale=3), nullable=True),
        sa.Column("input_tokens", sa.Integer(), nullable=True),
        sa.Column("output_tokens", sa.Integer(), nullable=True),
        sa.Column("total_tokens", sa.Integer(), nullable=True),
        sa.Column("context_chars", sa.Integer(), nullable=True),
        sa.Column("context_estimated_tokens", sa.Integer(), nullable=True),
        sa.Column("message_chars", sa.Integer(), nullable=True),
        sa.Column("metadata_chars", sa.Integer(), nullable=True),
        sa.Column("workflow_state_chars", sa.Integer(), nullable=True),
        sa.Column("tool_payload_chars", sa.Integer(), nullable=True),
        sa.Column("rag_chunk_chars", sa.Integer(), nullable=True),
        sa.Column("image_count", sa.Integer(), nullable=True),
        sa.Column("duplicate_seen_count", sa.Integer(), nullable=False),
        sa.Column("cost_record_id", sa.BigInteger(), nullable=True),
        sa.Column("error_type", sa.String(length=120), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("request_metadata", sa.JSON(), nullable=True),
        sa.Column("created_at", sa.TIMESTAMP(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("completed_at", sa.TIMESTAMP(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["agent_id"], ["agents.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["conversation_id"], ["conversations.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["cost_record_id"], ["unified_cost_records.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["ecosystem_id"], ["ecosystems.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["message_id"], ["messages.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["skill_execution_id"], ["skill_executions.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["workflow_execution_id"], ["workflow_executions.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_provider_call_attempts_agent_id", "provider_call_attempts", ["agent_id"])
    op.create_index("ix_provider_call_attempts_conversation_id", "provider_call_attempts", ["conversation_id"])
    op.create_index("ix_provider_call_attempts_cost_record_id", "provider_call_attempts", ["cost_record_id"])
    op.create_index("ix_provider_call_attempts_created", "provider_call_attempts", ["created_at"])
    op.create_index("ix_provider_call_attempts_ecosystem_created", "provider_call_attempts", ["ecosystem_id", "created_at"])
    op.create_index("ix_provider_call_attempts_ecosystem_id", "provider_call_attempts", ["ecosystem_id"])
    op.create_index("ix_provider_call_attempts_idempotency", "provider_call_attempts", ["idempotency_key"])
    op.create_index("ix_provider_call_attempts_message_id", "provider_call_attempts", ["message_id"])
    op.create_index("ix_provider_call_attempts_modality", "provider_call_attempts", ["modality"])
    op.create_index("ix_provider_call_attempts_operation", "provider_call_attempts", ["operation"])
    op.create_index("ix_provider_call_attempts_provider_model", "provider_call_attempts", ["provider", "model_name"])
    op.create_index("ix_provider_call_attempts_request_id", "provider_call_attempts", ["request_id"])
    op.create_index("ix_provider_call_attempts_skill_execution_id", "provider_call_attempts", ["skill_execution_id"])
    op.create_index("ix_provider_call_attempts_status", "provider_call_attempts", ["status"])
    op.create_index("ix_provider_call_attempts_workflow_execution_id", "provider_call_attempts", ["workflow_execution_id"])


def downgrade() -> None:
    op.drop_index("ix_provider_call_attempts_workflow_execution_id", table_name="provider_call_attempts")
    op.drop_index("ix_provider_call_attempts_status", table_name="provider_call_attempts")
    op.drop_index("ix_provider_call_attempts_skill_execution_id", table_name="provider_call_attempts")
    op.drop_index("ix_provider_call_attempts_request_id", table_name="provider_call_attempts")
    op.drop_index("ix_provider_call_attempts_provider_model", table_name="provider_call_attempts")
    op.drop_index("ix_provider_call_attempts_operation", table_name="provider_call_attempts")
    op.drop_index("ix_provider_call_attempts_modality", table_name="provider_call_attempts")
    op.drop_index("ix_provider_call_attempts_message_id", table_name="provider_call_attempts")
    op.drop_index("ix_provider_call_attempts_idempotency", table_name="provider_call_attempts")
    op.drop_index("ix_provider_call_attempts_ecosystem_id", table_name="provider_call_attempts")
    op.drop_index("ix_provider_call_attempts_ecosystem_created", table_name="provider_call_attempts")
    op.drop_index("ix_provider_call_attempts_created", table_name="provider_call_attempts")
    op.drop_index("ix_provider_call_attempts_cost_record_id", table_name="provider_call_attempts")
    op.drop_index("ix_provider_call_attempts_conversation_id", table_name="provider_call_attempts")
    op.drop_index("ix_provider_call_attempts_agent_id", table_name="provider_call_attempts")
    op.drop_table("provider_call_attempts")
