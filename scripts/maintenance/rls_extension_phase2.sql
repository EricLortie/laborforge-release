-- RLS extension, Phase 2: conversations / messages / content / files
-- ===================================================================
-- Tenant isolation today is single-layer for these tables: every query must
-- remember its ORM ecosystem_id filter. This extends the PROVEN memory-RLS
-- pattern (migration 7a1e9c0b2d4f) to the highest-sensitivity runtime data so
-- one missed filter can no longer leak across tenants.
--
-- DO NOT run this file directly against production. It is the reviewed BODY
-- for an alembic migration that must be authored from a NON-worktree checkout
-- of main (down_revision is resolved at authoring time — see
-- docs/deployment/RLS_EXTENSION_RUNBOOK.md, which also lists the mandatory
-- worker-session audit that gates this change).
--
-- Pattern (identical to 7a1e9c0b2d4f):
--   * The app sets `SET LOCAL app.ecosystem_id = '<id>'` per transaction via
--     the shared after_begin listener (modules/database_rls.py), installed in
--     the API middleware, the MCP entrypoint, and celery (celery_app.py).
--   * A missing/empty session var denies rows — fail-closed by design.
--   * laborforge_admin carries BYPASSRLS for cross-tenant work (migrations,
--     seeders, cross-tenant beat tasks via AdminSessionLocal).
--   * FORCE ROW LEVEL SECURITY so even the table owner is policy-bound.

-- ---------------------------------------------------------------------------
-- conversations: direct ecosystem_id column
-- ---------------------------------------------------------------------------
ALTER TABLE conversations ENABLE ROW LEVEL SECURITY;
ALTER TABLE conversations FORCE ROW LEVEL SECURITY;
CREATE POLICY tenant_isolation ON conversations
    USING (ecosystem_id = NULLIF(current_setting('app.ecosystem_id', true), '')::int)
    WITH CHECK (ecosystem_id = NULLIF(current_setting('app.ecosystem_id', true), '')::int);

-- ---------------------------------------------------------------------------
-- messages: NO ecosystem_id column — tenancy derives from the parent
-- conversation (same indirect pattern as memory_links -> agent_memories).
-- NOTE: the policy subquery is itself subject to the conversations policy
-- above, which is fine — both check the same session var.
-- ---------------------------------------------------------------------------
ALTER TABLE messages ENABLE ROW LEVEL SECURITY;
ALTER TABLE messages FORCE ROW LEVEL SECURITY;
CREATE POLICY tenant_isolation ON messages
    USING (EXISTS (
        SELECT 1 FROM conversations c
        WHERE c.id = messages.conversation_id
          AND c.ecosystem_id = NULLIF(current_setting('app.ecosystem_id', true), '')::int
    ))
    WITH CHECK (EXISTS (
        SELECT 1 FROM conversations c
        WHERE c.id = messages.conversation_id
          AND c.ecosystem_id = NULLIF(current_setting('app.ecosystem_id', true), '')::int
    ));

-- ---------------------------------------------------------------------------
-- content: direct ecosystem_id column
-- ---------------------------------------------------------------------------
ALTER TABLE content ENABLE ROW LEVEL SECURITY;
ALTER TABLE content FORCE ROW LEVEL SECURITY;
CREATE POLICY tenant_isolation ON content
    USING (ecosystem_id = NULLIF(current_setting('app.ecosystem_id', true), '')::int)
    WITH CHECK (ecosystem_id = NULLIF(current_setting('app.ecosystem_id', true), '')::int);

-- ---------------------------------------------------------------------------
-- files: direct ecosystem_id column
-- ---------------------------------------------------------------------------
ALTER TABLE files ENABLE ROW LEVEL SECURITY;
ALTER TABLE files FORCE ROW LEVEL SECURITY;
CREATE POLICY tenant_isolation ON files
    USING (ecosystem_id = NULLIF(current_setting('app.ecosystem_id', true), '')::int)
    WITH CHECK (ecosystem_id = NULLIF(current_setting('app.ecosystem_id', true), '')::int);

-- ---------------------------------------------------------------------------
-- Downgrade body (for the migration's downgrade())
-- ---------------------------------------------------------------------------
-- DROP POLICY tenant_isolation ON files;
-- ALTER TABLE files NO FORCE ROW LEVEL SECURITY;
-- ALTER TABLE files DISABLE ROW LEVEL SECURITY;
-- DROP POLICY tenant_isolation ON content;
-- ALTER TABLE content NO FORCE ROW LEVEL SECURITY;
-- ALTER TABLE content DISABLE ROW LEVEL SECURITY;
-- DROP POLICY tenant_isolation ON messages;
-- ALTER TABLE messages NO FORCE ROW LEVEL SECURITY;
-- ALTER TABLE messages DISABLE ROW LEVEL SECURITY;
-- DROP POLICY tenant_isolation ON conversations;
-- ALTER TABLE conversations NO FORCE ROW LEVEL SECURITY;
-- ALTER TABLE conversations DISABLE ROW LEVEL SECURITY;
