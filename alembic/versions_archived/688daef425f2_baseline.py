"""baseline

Revision ID: 688daef425f2
Revises: 
Create Date: 2025-11-01 02:36:18.648105

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '688daef425f2'
down_revision: Union[str, Sequence[str], None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """
    Upgrade schema.

    This project historically supported a "stamp head" reset path that created tables via
    SQLAlchemy metadata and then stamped Alembic. When running true migrations on a fresh
    empty database, we still need the core tables to exist early in the migration chain.

    We create the core application tables here so later migrations (which add/alter columns,
    and create feature tables) can run successfully.
    """
    bind = op.get_bind()

    # Import models to ensure Base.metadata is fully populated.
    from modules.database import Base  # noqa
    from modules import models  # noqa: F401

    seed_table_names = [
        # Core identity + tenancy
        "ecosystems",
        "users",
        "agents",
        "user_ecosystem_memberships",
        # Conversations / messages
        "conversations",
        "messages",
        # Workflows (referenced by conversations.workflow_id)
        "langgraph_workflows",
        "workflow_versions",
        "workflow_executions",
        "workflow_node_executions",
        # Tasks (used by workflow executions and scheduler)
        "tasks",
        # Provider models (pricing/capabilities; referenced by model resolution)
        "provider_models",
        # Memory
        "agent_memories",
        # Content
        "content",
        # OAuth client (used by auth flows)
        "oauth2_clients",
        # File storage system
        "file_storage_providers",
        "files",
        "file_versions",
        "file_processing_jobs",
        # Email providers (seeded for admin ecosystem, cascades)
        "email_providers",
        # Conversations: group chats / social
        "conversation_participants",
        # MCP registry tables (YAML seeding + jobs depend on these existing)
        "mcp_server_definitions",
        "mcp_server_instances",
        "agent_mcp_permissions",
        "mcp_discovered_tools",
        "mcp_tool_call_logs",
        # Database-backed logging (used by MCP + runtime error capture)
        "log_entries",
        "log_aggregations",
        "detailed_log_context",
        # Ecosystem-scoped API keys (read during bootstrap)
        "ecosystem_api_keys",
        # Search cost tracking (used by dashboard snapshot generation)
        "search_costs",
        "video_generation_costs",
        "avatar_generation_costs",
        # Test suite system (used by seed + post-seed smoke tests)
        "test_suites",
        "test_prompts",
        "test_variables",
        "test_executions",

        # Additional model tables that historically existed only under the stamp-head/create_all
        # reset path. These must exist for Alembic-based boots to match runtime expectations.
        "action_cost_assessments",
        "agent_analytics",
        "agent_forks",
        "agent_quotas",
        "agent_response_reviews",
        "agent_reviews",
        "artifact_manifests",
        "conversation_analytics",
        "ecosystem_analytics",
        "ecosystem_document_chunks",
        "ecosystem_followers",
        "ecosystem_forks",
        "ecosystem_quotas",
        "ecosystem_reviews",
        "ecosystem_task_approval_rules",
        "job_results",
        "llm_cost_records",
        "memory",
        "memory_extraction_tracking",
        "model_pricing_data",
        "oauth2_access_tokens",
        "oauth2_authorization_codes",
        "oauth2_authorizations",
        "oauth2_refresh_tokens",
        "pending_invites",
        "platform_analytics",
        "prompt_graph_executions",
        "prompt_graphs",
        "provider_model_capability_history",
        "public_interaction_limits",
        "public_interactions",
        "resource_trigger_rules",
        "review_activities",
        "review_assignments",
        "rlhf_signals",
        "task_approvals",
        "user_sessions",
        "vector_audit_logs",
        "vector_db_analytics",
    ]

    # Exclude library-managed tables; these are not part of the core schema bootstrap.
    excluded_table_names = {
        "checkpoints",
        "checkpoint_blobs",
        "checkpoint_writes",
        "checkpoint_migrations",
        "apscheduler_jobs",
        # Federation tables: created by migration 3e7cd5998930 and 4f8a9b0c1d2e, not baseline
        "federated_peers",
        "federation_config",
        "federation_abuse_reports",
        "peer_agent_cache",
        "federated_content_access",
        "federated_invocation_traces",
        "a2a_tasks",
    }

    # Tables that have columns added by later migrations.
    # These MUST NOT be created via create_all() because models.py includes
    # columns that don't exist in the baseline schema. Instead, create_all()
    # will create them, but we immediately drop the columns that
    # shouldn't exist yet (they're added by later migrations).
    tables_with_later_columns = {
        "conversations": ["federated_access", "remote_participants", "federated_message_count", "allow_remote_invocation"],
        "content": ["federated_access", "federated_access_policy", "federated_access_log_count"],
        "messages": ["remote_instance_id", "remote_agent_id", "federation_trace_id"],
        "ecosystems": ["ga_measurement_id"],  # Added by migration 491679197c7a
    }

    def _closure(names: set[str]) -> set[str]:
        """
        Compute FK dependency closure for a set of table names.
        If a table has an FK to another table, include that referenced table.
        """
        expanded: set[str] = set(n for n in names if n not in excluded_table_names)
        changed = True
        while changed:
            changed = False
            for table_name in list(expanded):
                t = Base.metadata.tables.get(table_name)
                if t is None:
                    continue
                for fk in t.foreign_keys:
                    try:
                        ref_name = fk.column.table.name
                    except Exception:
                        continue
                    if ref_name in excluded_table_names:
                        continue
                    if ref_name not in expanded:
                        expanded.add(ref_name)
                        changed = True
        return expanded

    table_names_to_create = _closure(set(seed_table_names))

    # Create in dependency order using SQLAlchemy's sorted_tables.
    tables = [t for t in Base.metadata.sorted_tables if t.name in table_names_to_create and t.name not in excluded_table_names]

    if tables:
        # Create only the core tables required for subsequent migrations.
        # checkfirst=True ensures reruns are safe.
        Base.metadata.create_all(bind=bind, tables=tables, checkfirst=True)

    # Drop federation columns that were created by create_all() but shouldn't exist yet.
    # These columns are added by migration 4f8a9b0c1d2e, not baseline.
    # We drop them here so the migration can add them properly.
    for table_name, columns in tables_with_later_columns.items():
        for col_name in columns:
            try:
                # Check if column exists before trying to drop
                result = bind.execute(sa.text(
                    "SELECT 1 FROM information_schema.columns "
                    "WHERE table_name = :table AND column_name = :col"
                ), {"table": table_name, "col": col_name})
                if result.fetchone():
                    bind.execute(sa.text(f'ALTER TABLE {table_name} DROP COLUMN IF EXISTS {col_name}'))
            except Exception:
                pass  # Column doesn't exist or table doesn't exist, that's fine


def downgrade() -> None:
    """Downgrade schema."""
    # Intentionally no-op: this is a baseline initializer.
    return
