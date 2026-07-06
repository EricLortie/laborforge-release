# Stale-doc register

Output of the documentation-hygiene pass from the 2026-06 capability audit
([`PLATFORM_COMPLETENESS_REPORT.md`](PLATFORM_COMPLETENESS_REPORT.md) §11). Every doc an audit agent
flagged "stale" was **re-read and triaged before any action** — verifier flags are not gospel, and one
turned out to be a false positive.

Only docs that actively misdescribe the platform's *current* shape got a deprecation banner. Dated
historical records (fix logs, incident analyses, completed-migration notes) are kept as-is: they are
self-evidently dated and marked resolved, so they don't mislead a reader.

| Doc | Verdict | Note |
|---|---|---|
| `docs/architecture/privacy/PRIVACY_VISIBILITY_MATRIX.md` | **Deprecated** (banner) | 2025-10 design draft proposing a visibility taxonomy (`unlisted/read-only/interactive/community/template`) that **never shipped** and contradicts the real ladder (`private/participants/ecosystem/authenticated/public`). |
| `docs/COMPREHENSIVE_STACK_ANALYSIS.md` | **Deprecated** (banner) | Early-2026 point-in-time stack analysis; superseded by `docs/audit/`. |
| `docs/architecture/FEDERATION_POSTURE_ATTESTATION.md` | **Not stale — false positive** | The audit flagged it "superseded by VC model," but the doc describes a *shipped, current* feature (Phase 1 posture: `GET /api/public/posture`, `modules/federation/posture/`). Left as-is; the flag was wrong. |
| `docs/analysis/BOOTSTRAP_TASK_FIX.md` | Historical (no action) | Dated fix log (2025-11), marked ✅ FIXED. |
| `docs/analysis/CONVERSATION_EXECUTION_ISSUES_2025-10-23.md` | Historical (no action) | Dated incident analysis (2025-10). |
| `docs/analysis/MIGRATION_52082945959f_ANALYSIS.md` | Historical (no action) | Dated migration note (2024-10), resolved. |
| `docs/migrations/CONTENT_CATEGORIES_YAML_MIGRATION.md` | Historical (no action) | Completed migration log (2025-01, v0.36.1). |
| `docs/implementation-history/VECTOR_CONTENT_INTEGRATION_PLAN.md` | Historical (already archived) | A plan doc already living under `implementation-history/`. |
| `docs/development/AUDIT_SKILLS_INDEX.md` | Needs owner review | Index of Cursor `.agents/skills/` audit skills; staleness depends on whether those skills still exist. Not platform docs. |
| `docs/features/JOBS_APP_STORE_REMAINING_WORK.md` | Needs owner review | A "remaining work" checklist; some items may now be done. |

*Generated 2026-06-27 as part of the access-capability audit (Phase 5, documentation hygiene).*
