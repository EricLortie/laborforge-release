# Skill and workflow prompt templates

This document defines **which template dialect applies where** in LaborForge, how prompts are resolved at runtime, and how to validate changes before launch.

## Skill templates (`prompt_template` in skill YAML)

**Locations**

- System skills: `imports/packages/platform/system/skills/**/*.yaml`
- Ecosystem-packaged skills: `imports/packages/platform/ecosystems/*/skills/**/*.yaml`

**Runtime**

- Resolved in [`SkillExecutionService._resolve_prompt`](../../modules/services/skill_execution_service.py) via [`TemplateEngine`](../../modules/utils/template_engine.py) with the skill’s JSON input as the context dict.

**Supported syntax** (see module docstring for the canonical list)

- `{{variable}}` and dotted keys where the context is nested dicts
- `{{#if name}}` … `{{else}}` … `{{/if}}` (truthy check only; no string equality)
- `{{#unless name}}` … `{{/unless}}`

**Not supported** (validated by `TemplateEngine.validate_template`; CI fails if present)

- `{{#each}}`, `{{#eq}}`, `{{#with}}`, or any `{{#helper}}` other than `if` / `unless`
- `{{this}}`, `{{/each}}`, `{{/eq}}`

For “pick branch by enum value” or “iterate a list”, use prose instructions and/or substitute whole fields (e.g. `{{labels}}`) instead of loops.

**Execution-time behavior**

- By default, template validation issues are **logged as warnings** and resolution still runs (avoids surprise outages during rollout).
- Set environment variable `SKILL_TEMPLATE_STRICT` to `1`, `true`, or `yes` to **raise** on invalid templates (recommended for dev/staging when tightening content).

**Seeding and discovery**

- Packaged YAML is the source of truth until DB sync; after editing templates, use your normal **seed / package import** path so `Skill.prompt_template` in the database matches Git.
- Public discovery returns `prompt_template` from [`modules/api/discover.py`](../../modules/api/discover.py); consumers should treat it as **unresolved** template text unless they apply the same rules as `TemplateEngine`.

## Workflow node messages (`message` in `workflows.yaml`)

**Location**

- `imports/packages/platform/system/workflows.yaml` (and other workflow definitions loaded by the workflow executor)

**Runtime**

- Interpolated with **Jinja2** in [`WorkflowNode._interpolate`](../../modules/workflows/nodes/base.py).
- Legacy packaged strings may still use Handlebars-style `{{#if}}` / `{{#each}}`; those are converted to Jinja **before** `SandboxedEnvironment.from_string` via `_convert_legacy_handlebars_templates` in the same module.

Author new workflow text in **Jinja2** when possible (`{% if %}`, `{% for %}`, `{{ input.foo }}`, filters).

## Job scheduled prompts (not `TemplateEngine`)

**Location**

- `imports/packages/jobs/**/job.yaml` → `scheduled_tasks[].prompt`

These are **plain instructions** for agent tasks, not `TemplateEngine` strings. They must align with **real MCP tool names** and parameters for the job’s `tool_policy` / MCP bindings (same discipline as skills, different mechanism).

## Continuous integration

- [`tests/unit/utils/test_template_engine.py`](../../tests/unit/utils/test_template_engine.py) runs `yaml.safe_load` on packaged skill files and `TemplateEngine.validate_template` on every `prompt_template`.
- Run in Docker: `docker exec laborforge-dev-api-1 pytest tests/unit/utils/test_template_engine.py -v --tb=short`

## Post-launch direction (not scheduled here)

Choose one track and record an ADR when you have usage data:

1. **Extend `TemplateEngine`** with `{{#each}}`, comparisons, etc., while keeping the small skill surface, **or**
2. **Migrate skill `prompt_template` to Jinja2** (align with workflows) with a compatibility period and migration tooling.

Until then, keep skills on the minimal dialect above and workflows on Jinja2.
