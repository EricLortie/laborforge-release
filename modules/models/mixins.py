# modules/models/mixins.py
"""
Shared SQLAlchemy mixins and column factories.

Centralises column shapes that recur across many models so a regression in
one place doesn't silently drift from the others. Add a new mixin or
factory here whenever you spot the same handful of columns being
re-declared with subtly different defaults across tables.

Right now this covers:
  - The ``provider_config`` JSONB blob on every tenant-configured external
    provider record (file storage, email, phone, calendar, project, comms,
    OAuth, secrets).
  - The full ``ProviderRecordMixin`` triplet
    (``provider_name`` + ``provider_config`` + ``is_active``) for new
    provider tables.
  - ``CreatedByMixin`` and ``UpdatedByMixin`` for actor-attribution audit
    columns. The convention for when each should be applied is documented
    on the mixin itself.
"""

from sqlalchemy import Boolean, Column, ForeignKey, Integer, String
from sqlalchemy.dialects.postgresql import JSONB


def provider_config_column() -> Column:
    """Canonical ``provider_config`` JSONB column.

    Every tenant-configured external-provider record uses a JSONB kwargs
    blob to carry provider-specific configuration. The shape is always:

    - ``JSONB`` (key access via Postgres operators)
    - ``nullable=False`` so a row always carries some config (even ``{}``)
    - ``default=dict`` so callers don't have to remember to pass ``{}``
      and so we don't share a mutable class-level default across rows

    Use as ``provider_config = provider_config_column()`` so the column lands
    in the same physical position the model previously placed it — keeping
    autogenerate diffs to "shape change" rather than "column reorder".
    """
    return Column(JSONB, nullable=False, default=dict)


class ProviderRecordMixin:
    """Shape shared by every tenant-configured external provider record.

    A "provider record" is one of: FileStorageProvider, EmailProvider,
    PhoneProvider, CalendarProvider, ProjectProvider, CommunicationProvider,
    etc. Each one represents a tenant's hookup to an external service: an
    implementation slug (``provider_name``), a kwargs blob (``provider_config``),
    and an enabled bit (``is_active``).

    Apply this mixin only to NEW provider tables. Existing tables already
    declare these columns inline with provider-specific comments, and
    swapping them for mixin columns reorders the rest of the table under
    autogenerate — pure noise without behavioural benefit. For existing
    tables, use :func:`provider_config_column` to standardise the kwargs
    blob in place while leaving sibling columns alone.
    """

    provider_name = Column(String, nullable=False)
    provider_config = Column(JSONB, nullable=False, default=dict)
    is_active = Column(Boolean, default=True, nullable=False)


# ---------------------------------------------------------------------------
# Actor-attribution audit columns
# ---------------------------------------------------------------------------
#
# Two related but DIFFERENT mixins. The "rollout decision" baked into this
# split is:
#
#   - ``CreatedByMixin`` is applied broadly. ~25 existing models already
#     carry ``created_by_user_id`` / ``created_by_agent_id`` because "who
#     made this row" is consistently useful for UI, analytics, federation
#     attribution, and moderation.
#
#   - ``UpdatedByMixin`` is applied SELECTIVELY. Only three existing models
#     carry ``updated_by_*`` (ConversationScratchpad, LoadState,
#     EcosystemTaskConfig) and that is the right set: rows that are
#     actively edited by multiple actors over time, where "who touched
#     this most recently" is independently interesting from "who created
#     it". Applying ``UpdatedByMixin`` to write-once tables is just dead
#     bytes — the column would always equal ``created_by_*`` or stay NULL.
#
# When adding a new model:
#   - ALWAYS take ``CreatedByMixin`` unless the rows are pure system
#     state with no human/agent author (e.g., periodic snapshots).
#   - Take ``UpdatedByMixin`` ONLY when the row is mutable AND the editor
#     is interesting to track separately from the creator. Default no.
# ---------------------------------------------------------------------------


class CreatedByMixin:
    """Audit who created the row (user OR agent — populate exactly one).

    Apply broadly. Nullable because a row may legitimately have neither
    (e.g. seeded fixtures, system-generated records). Use ``ondelete=SET NULL``
    so deleting the user/agent doesn't cascade-delete their historical rows.
    """

    created_by_user_id = Column(
        Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True
    )
    created_by_agent_id = Column(
        Integer, ForeignKey("agents.id", ondelete="SET NULL"), nullable=True, index=True
    )


class UpdatedByMixin:
    """Audit who last edited the row (user OR agent — populate exactly one).

    Apply SELECTIVELY (see module-level comment). Use only when the rows
    are mutable AND the most-recent editor is interesting to track
    separately from the creator. Most models don't need this.
    """

    updated_by_user_id = Column(
        Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    updated_by_agent_id = Column(
        Integer, ForeignKey("agents.id", ondelete="SET NULL"), nullable=True
    )
