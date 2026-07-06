-- One-off installer for the system-full-access job.
-- Idempotent. Safe to re-run. Matches the YAML under
-- imports/packages/jobs/system-full-access/ so a future full-reseed
-- yields the same state.
--
-- Addresses: admin agent previously had 15 allow-list-only jobs and no
-- fallback_to_all, so newly-discovered MCP tools never surfaced to it.

BEGIN;

-- 1) JobTemplate.
INSERT INTO job_templates (
    owner_ecosystem_id, slug, display_name, description, category,
    visibility, assignability, tool_policy, mcp_requirements,
    is_published, published_at, created_at, updated_at
) VALUES (
    1, 'system-full-access', 'System Full Access',
    'Grants visibility of every enabled MCP tool via fallback_to_all. Reserved for platform-level system agents (admin).',
    'platform', 'system', 'system_only',
    '{"fallback_to_all": true, "always_include": [], "always_exclude": []}'::json,
    '{"requirements": []}'::json,
    true, now(), now(), now()
)
ON CONFLICT DO NOTHING;

\set template_slug 'system-full-access'

-- 2) JobRelease 1.0.0.
INSERT INTO job_releases (template_id, version, manifest_json, created_at)
SELECT jt.id, '1.0.0',
    '{"slug":"system-full-access","display_name":"System Full Access","description":"Grants visibility of every enabled MCP tool via fallback_to_all.","tool_policy":{"fallback_to_all":true,"always_include":[],"always_exclude":[]},"required_capabilities":["admin.diagnostics","admin.logs","admin.platform_stats","mcp.*"],"mcp_requirements":{"requirements":[]}}'::json,
    now()
FROM job_templates jt
WHERE jt.slug = 'system-full-access'
ON CONFLICT ON CONSTRAINT uq_job_release_template_version DO NOTHING;

-- 3) JobInstall in admin ecosystem.
INSERT INTO job_installs (ecosystem_id, release_id, status, install_config_overrides, created_at, updated_at)
SELECT 1, jr.id, 'installed', '{}'::json, now(), now()
FROM job_releases jr
JOIN job_templates jt ON jt.id = jr.template_id
WHERE jt.slug = 'system-full-access' AND jr.version = '1.0.0'
ON CONFLICT ON CONSTRAINT uq_job_install_ecosystem_release DO NOTHING;

-- 4) Assign to admin agent.
INSERT INTO agent_job_assignments (
    agent_id, team_id, org_role_id, job_install_id,
    stack_order, assignment_overrides, is_active,
    created_at, updated_at
)
SELECT 1, NULL, NULL, ji.id, 100, '{}'::json, true, now(), now()
FROM job_installs ji
JOIN job_releases jr ON jr.id = ji.release_id
JOIN job_templates jt ON jt.id = jr.template_id
WHERE ji.ecosystem_id = 1 AND jt.slug = 'system-full-access' AND jr.version = '1.0.0'
ON CONFLICT ON CONSTRAINT uq_job_assignment_agent
    DO UPDATE SET is_active = true, updated_at = now();

COMMIT;

-- Report final state.
SELECT 'template'::text AS kind, jt.id::text AS id, jt.slug AS detail
FROM job_templates jt
WHERE jt.slug='system-full-access'
UNION ALL
SELECT 'release', jr.id::text, jr.version
FROM job_releases jr JOIN job_templates jt ON jt.id = jr.template_id
WHERE jt.slug='system-full-access'
UNION ALL
SELECT 'install', ji.id::text, ji.status
FROM job_installs ji
JOIN job_releases jr ON jr.id = ji.release_id
JOIN job_templates jt ON jt.id = jr.template_id
WHERE jt.slug='system-full-access' AND ji.ecosystem_id = 1
UNION ALL
SELECT 'assignment', aja.id::text,
    CASE WHEN aja.is_active THEN 'active' ELSE 'inactive' END
FROM agent_job_assignments aja
JOIN job_installs ji ON ji.id = aja.job_install_id
JOIN job_releases jr ON jr.id = ji.release_id
JOIN job_templates jt ON jt.id = jr.template_id
WHERE aja.agent_id = 1 AND jt.slug='system-full-access';
