"""AdminServer Tool Mixins.

This package holds the per-domain mixin classes (Ecosystem, Federation,
Degradation, ProviderHealth, Diagnostics, Agent, Job, Integrity,
Platform, SelfHealing, BugReport, RagTiered, CustomField,
ActivityReport, State, Timeline, InfrastructureSecurity,
PackageAnalyzer, SBOM, Eval, PersonaAudit, IdentityCoherence,
ConsentConvergence, ConditionResolution, AgentSelfConfigure,
AgentSelfServe — and any future additions) that ``AdminServer``
composes in ``modules/mcp_servers/admin/server.py``.

This module intentionally does NOT re-export those classes. Each
mixin is imported by ``server.py`` via its full module path
(``from modules.mcp_servers.admin.tools.<name> import <X>Mixin``)
so the dependency edge is explicit at the call site and grep-able
end-to-end. A package-level ``__all__`` manifest would only drift
out of sync with the file system — as it did until 2026-05 — and
silently mask which mixins are actually wired up.

If you need a programmatic listing of available mixins, walk
``__path__`` with ``pkgutil`` (see
``tests/unit/mcp_servers/test_module_imports_smoke.py``) rather
than maintaining a hand-edited list here.
"""
