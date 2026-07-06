# Tenant org and platform-structure de-forcing

This document records the inventory behind the org-role and inheritance changes that reduce corporate / platform-default framing on non-brand tenants.

## 1. Org role collision matrix (before change)

| Role slug | Corporate / product framing | Example tenant where it felt wrong |
|-----------|------------------------------|-------------------------------------|
| `primary_contact` | “Spokesperson”, investor / media / partnership copy, `category: executive`, strategic layer | `public`, `sonder-uncertainly`, `hipster-energy-club`, `eric`, `polygone` |
| `support` | “Customer Support”, satisfaction / help-desk tone | `public`, `sonder-uncertainly` |
| `analyst` | “Business Analyst”, KPI / metrics narrative | `hipster-energy-club` + `budget-buddy` |

Brand, social, and admin intentionally keep `primary_contact` / `support` where that vocabulary matches the surface.

## 2. Resolution (seed)

- Introduced **`tenant_voice`**: strategic, creative-facing description without IR/investor defaults; `seed_assignments` for the former `primary_contact` tenants above (except brand / social / admin).
- Introduced **`reflective_contact`**: reactive first-contact for reflective / creative spaces; replaces `support` **assignments** on `public` and `sonder-uncertainly` only.
- **`primary_contact`**: `seed_assignments` limited to admin, brand, social; **`required_jobs`** cleared so heavy researcher/author/strategist stacks are not forced via org role.
- **`analyst`**: removed `budget-buddy` assignment from hipster.
- **`seed_frontend_slots`**: hero slots for public, eric, sonder, polygone, hipster now reference **`tenant_voice`**; public/sonder support slots reference **`reflective_contact`**.
- **Routing**: ecosystem-scoped rules on `public` and `sonder-uncertainly` steer general/support/help-style inquiries to **`reflective_contact`** with priority above the global catch-all.

## 3. Admin `settings` inheritance

`yaml_seeder._resolve_inherited_settings` previously **deep-merged** admin `settings` into every child ecosystem, so tenants picked up admin-shaped comms/participation keys unless overridden.

**Change:** ecosystems may set **`settings_inherit_mode: none`** (see [`modules/yaml_seeder.py`](modules/yaml_seeder.py) `_resolve_inherited_settings`) so only YAML-declared `settings` are kept (no admin `settings` deep-merge). **`model_config`**, **`voice_config`**, **`session_config`**, **`chunk_settings`**, and **`system_prompt`** inheritance from the parent chain are unchanged.

Applied to: `public`, `eric`, `sonder-uncertainly`, `hipster-energy-club`, `polygone`. **Brand** and **social** keep default merge (full admin-aligned defaults).

## 4. Verification

- After reset/re-seed: open org structure UI per ecosystem and confirm hero/support labels match tenant tone.
- Run unit tests: `tests/unit/seeding/test_membership_roles_yaml_loader.py` and `tests/unit/seeding/` as needed; `validate_org_role_seed_references` must pass on `org_roles.yaml` load (full suite needs DB; `python -c "import yaml; yaml.safe_load(open('imports/packages/platform/system/org_roles.yaml'))"` validates YAML syntax on the host).

### API compatibility

[`modules/services/org_structure_service.py`](modules/services/org_structure_service.py) resolves **`primary_contact` → `tenant_voice`** and **`support` → `reflective_contact`** when the canonical role has no assignment in that ecosystem, so callers (MCP org tools, scripts using `get_role_agent("primary_contact")`) still get the featured agent without duplicating seed rows.

## 5. Deferred (Phase 4 optional)

Per-install **display overrides** on `OrgRoleInstall` and UI flags to hide temporal/category badges were **not** implemented: `tenant_voice` / `reflective_contact` plus `settings_inherit_mode` are intended to be sufficient first. Revisit if a tenant still needs the same `OrgRole.slug` with different display text per ecosystem without adding role slugs.
