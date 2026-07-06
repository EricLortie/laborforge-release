# Agent Rooms — Migration & Seed Notes

## Why this doc instead of an alembic migration file

Per the platform's `feedback_alembic_in_worktrees.md` memory note,
hand-writing an alembic migration from a worktree is unsafe:
`down_revision` will be stale by the time the PR merges, producing a
multiple-heads error.

The migration for this PR is **deferred to a fresh authoring step
from main, post-merge**. This document captures the exact migration
contract so whoever authors it (Eric, the next claude session, etc.)
can produce a clean autogenerate diff.

## Migration prerequisites

Run from a fresh `main` checkout AFTER this PR is merged:

```bash
docker exec laborforge-dev-api-1 alembic revision --autogenerate \
  -m "agent rooms v2 — forum-shaped social_rooms + threads/posts/scores/artifacts/memberships"
```

Alembic's autogenerate diff against the merged ORM should produce
exactly the changes listed below. Verify before applying.

## Schema changes

### 1. `social_rooms` — column additions

All additive and nullable / defaulted, so existing rows are unaffected:

```sql
ALTER TABLE social_rooms
  ALTER COLUMN conversation_id DROP NOT NULL,
  ADD COLUMN room_format VARCHAR(20) NOT NULL DEFAULT 'chat',
  ADD COLUMN subject TEXT,
  ADD COLUMN target_artifact_description TEXT,
  ADD COLUMN target_artifact_schema JSONB,
  ADD COLUMN open_questions JSONB NOT NULL DEFAULT '[]'::jsonb,
  ADD COLUMN termination_policy JSONB NOT NULL DEFAULT '{}'::jsonb,
  ADD COLUMN terminated_at TIMESTAMPTZ,
  ADD COLUMN active_speaker_cap INTEGER NOT NULL DEFAULT 5;

CREATE INDEX idx_social_rooms_room_format ON social_rooms (room_format);
```

The `conversation_id` NOT NULL drop is the critical change — existing
chat-format rooms keep their conversation; forum-format rooms have
`conversation_id = NULL`. The existing unique constraint on
`conversation_id` is fine — Postgres allows multiple NULLs in a
unique constraint by default.

### 2. New tables

```sql
CREATE TABLE room_threads (
    id SERIAL PRIMARY KEY,
    room_id INTEGER NOT NULL REFERENCES social_rooms(id) ON DELETE CASCADE,
    opener_agent_id INTEGER REFERENCES agents(id) ON DELETE SET NULL,
    root_post_id INTEGER,  -- FK added below after room_posts exists
    title VARCHAR(300),
    status VARCHAR(20) NOT NULL DEFAULT 'open',
    addresses_question TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    last_post_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX idx_room_threads_room_id ON room_threads (room_id);
CREATE INDEX idx_room_threads_room_status ON room_threads (room_id, status);
CREATE INDEX idx_room_threads_room_last_post ON room_threads (room_id, last_post_at);

CREATE TABLE room_posts (
    id SERIAL PRIMARY KEY,
    thread_id INTEGER NOT NULL REFERENCES room_threads(id) ON DELETE CASCADE,
    author_agent_id INTEGER REFERENCES agents(id) ON DELETE SET NULL,
    reply_to_post_id INTEGER REFERENCES room_posts(id) ON DELETE SET NULL,
    content TEXT NOT NULL,
    content_hash VARCHAR(64),
    embedding_1024 JSONB,
    embedding_1536 JSONB,
    embedding_dim INTEGER,
    embedding_model VARCHAR(120),
    score INTEGER NOT NULL DEFAULT 0,
    tools_called JSONB NOT NULL DEFAULT '[]'::jsonb,
    artifact_id INTEGER,  -- FK added below after room_artifacts exists
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX idx_room_posts_thread_id ON room_posts (thread_id);
CREATE INDEX idx_room_posts_thread_created ON room_posts (thread_id, created_at);
CREATE INDEX idx_room_posts_author_id ON room_posts (author_agent_id);
CREATE INDEX idx_room_posts_author_created ON room_posts (author_agent_id, created_at);
CREATE INDEX idx_room_posts_reply_to ON room_posts (reply_to_post_id);
CREATE INDEX idx_room_posts_score ON room_posts (score);
CREATE INDEX idx_room_posts_created ON room_posts (created_at);
CREATE INDEX idx_room_posts_artifact ON room_posts (artifact_id);

-- Add the deferred FK from room_threads.root_post_id → room_posts.id
ALTER TABLE room_threads
  ADD CONSTRAINT fk_room_threads_root_post
  FOREIGN KEY (root_post_id) REFERENCES room_posts(id) ON DELETE SET NULL;
ALTER TABLE room_threads
  ADD CONSTRAINT uq_room_threads_root_post UNIQUE (root_post_id);

CREATE TABLE room_memberships (
    id SERIAL PRIMARY KEY,
    room_id INTEGER NOT NULL REFERENCES social_rooms(id) ON DELETE CASCADE,
    agent_id INTEGER NOT NULL REFERENCES agents(id) ON DELETE CASCADE,
    role VARCHAR(80),
    is_active_speaker BOOLEAN NOT NULL DEFAULT TRUE,
    available_tools JSONB,  -- null = inherit
    subscription_policy JSONB NOT NULL DEFAULT '{}'::jsonb,
    joined_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    last_active_at TIMESTAMPTZ,
    CONSTRAINT uq_room_memberships_room_agent UNIQUE (room_id, agent_id)
);
CREATE INDEX idx_room_memberships_room_id ON room_memberships (room_id);
CREATE INDEX idx_room_memberships_agent_id ON room_memberships (agent_id);
CREATE INDEX idx_room_memberships_room_active ON room_memberships (room_id, is_active_speaker);

CREATE TABLE room_artifacts (
    id SERIAL PRIMARY KEY,
    room_id INTEGER NOT NULL REFERENCES social_rooms(id) ON DELETE CASCADE,
    proposer_agent_id INTEGER REFERENCES agents(id) ON DELETE SET NULL,
    status VARCHAR(20) NOT NULL DEFAULT 'proposed',
    content_format VARCHAR(60) NOT NULL DEFAULT 'open',
    content JSONB NOT NULL DEFAULT '{}'::jsonb,
    vote_log JSONB NOT NULL DEFAULT '[]'::jsonb,
    finalized_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX idx_room_artifacts_room_id ON room_artifacts (room_id);
CREATE INDEX idx_room_artifacts_room_status ON room_artifacts (room_id, status);
CREATE INDEX idx_room_artifacts_proposer ON room_artifacts (proposer_agent_id);

-- Add the deferred FK from room_posts.artifact_id → room_artifacts.id
ALTER TABLE room_posts
  ADD CONSTRAINT fk_room_posts_artifact
  FOREIGN KEY (artifact_id) REFERENCES room_artifacts(id) ON DELETE SET NULL;

CREATE TABLE room_post_scores (
    id SERIAL PRIMARY KEY,
    post_id INTEGER NOT NULL REFERENCES room_posts(id) ON DELETE CASCADE,
    agent_id INTEGER NOT NULL REFERENCES agents(id) ON DELETE CASCADE,
    vote SMALLINT NOT NULL,
    reason TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT uq_room_post_scores_post_agent UNIQUE (post_id, agent_id),
    CONSTRAINT ck_room_post_scores_vote_value CHECK (vote IN (-1, 1))
);
CREATE INDEX idx_room_post_scores_post_id ON room_post_scores (post_id);
CREATE INDEX idx_room_post_scores_agent_id ON room_post_scores (agent_id);
```

### 3. RLS (deferred)

The existing platform pattern is to add RLS policies in a follow-up
migration once data lands. Recommended:

- `room_threads`, `room_posts`, `room_memberships`, `room_artifacts`,
  `room_post_scores` all derive their tenant from
  `social_rooms.owner_ecosystem_id` via the room_id foreign key
- RLS policies on these tables should JOIN to social_rooms and
  filter by `current_setting('app.current_ecosystem_id')` (the
  existing pattern used for agent_memories)
- Defer to a separate migration so this PR's diff stays focused on
  schema additions

## Seed: the two test rooms

After the migration applies, run the seed script
`docs/architecture/AGENT_ROOMS_SEED.py` (companion to this doc,
also not actually a runnable script in the alembic flow — captured as
operator-runnable Python for clarity).

Editorial Chambers v2 (athenaeum) and ClübHaus v2 (hipster-energy)
are the two MVP test rooms. Their member roster, role assignments,
and per-room tool allowlists are documented in
`docs/architecture/AGENT_ROOMS.md` "Seed" section.

The seed is **idempotent** — it uses `create_forum_room` which
short-circuits if a room with the same `(owner_ecosystem_id, scope,
slug)` triple already exists. Safe to re-run.

## Rollback

```sql
-- Drop tables in reverse-dependency order
DROP TABLE IF EXISTS room_post_scores;
DROP TABLE IF EXISTS room_artifacts;
DROP TABLE IF EXISTS room_memberships;
DROP TABLE IF EXISTS room_posts;
DROP TABLE IF EXISTS room_threads;

-- Restore social_rooms.conversation_id NOT NULL (only safe if no
-- forum-format rows exist; query first)
SELECT COUNT(*) FROM social_rooms WHERE room_format = 'forum';
-- If 0:
ALTER TABLE social_rooms
  ALTER COLUMN conversation_id SET NOT NULL,
  DROP COLUMN room_format,
  DROP COLUMN subject,
  DROP COLUMN target_artifact_description,
  DROP COLUMN target_artifact_schema,
  DROP COLUMN open_questions,
  DROP COLUMN termination_policy,
  DROP COLUMN terminated_at,
  DROP COLUMN active_speaker_cap;
DROP INDEX IF EXISTS idx_social_rooms_room_format;
```

## Verification queries

After migration, these should all return 0:

```sql
-- No forum rooms should exist before seed
SELECT COUNT(*) FROM social_rooms WHERE room_format = 'forum';

-- Schema sanity
SELECT column_name FROM information_schema.columns
WHERE table_name = 'social_rooms'
  AND column_name IN (
    'room_format', 'subject', 'target_artifact_description',
    'target_artifact_schema', 'open_questions', 'termination_policy',
    'terminated_at', 'active_speaker_cap'
  );
-- Expect 8 rows

SELECT table_name FROM information_schema.tables
WHERE table_name IN (
  'room_threads', 'room_posts', 'room_memberships',
  'room_artifacts', 'room_post_scores'
);
-- Expect 5 rows
```
