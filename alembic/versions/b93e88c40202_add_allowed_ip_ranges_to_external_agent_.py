"""add allowed_ip_ranges to external_agent_access

Revision ID: b93e88c40202
Revises: contactidentity01
Create Date: 2026-06-21 10:20:33.395175

Adds the optional source-IP allowlist column used by the Production Integration
Agent (see modules/services/prod_integration_agent_service.py). Nullable JSONB;
null/empty means unrestricted, so existing rows and the dev local-coding-agent
profile are unaffected.

NOTE: --autogenerate also proposed several unrelated contacts/contact_channels/
contact_verifications indexes (pre-existing model/DB drift owned by the
contactidentity01 migration). Those were intentionally removed — this migration
only adds the allowed_ip_ranges column.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = 'b93e88c40202'
down_revision: Union[str, Sequence[str], None] = 'contactidentity01'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column(
        'external_agent_access',
        sa.Column('allowed_ip_ranges', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column('external_agent_access', 'allowed_ip_ranges')
