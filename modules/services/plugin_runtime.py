"""PluginRuntime — dispatch an approved plugin entry point into a sandbox.

Backend-agnostic: picks the E2B microVM when ``E2B_API_KEY`` is set, else the
free self-hosted LocalSandbox (see ``executors/local_sandbox.py``). Never raises
into the caller — failures come back as ``PluginResult(ok=False, ...)`` (mirrors
InstinctService). Phase 2 of the tenant plugin system.

Flow: resolve the ``TenantPlugin`` row (must be ``approved`` + active) → read the
plugin source from its package and verify the checksum matches the audited row
(tamper detection) → build a runnable script (source + a harness that calls the
entry point on the typed input and prints the result) → dispatch to the backend
in a scrubbed sandbox → parse + validate ``output`` against the entry point's
``output_schema``. See docs/plans/TENANT_PLUGIN_SYSTEM.md §2.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import threading
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)

# On-disk root for plugin package source (dev/seeded plugins). Overridable so the
# runtime is not pinned to the seed tree.
_PLUGINS_ROOT = os.environ.get("LF_PLUGINS_ROOT", "imports/packages/plugins")

_OK = "__LF_PLUGIN_OK__"
_ERR = "__LF_PLUGIN_ERR__"

# Installed just before the entry point is called when the plugin declares no
# egress allowlist. A soft, in-process block (the microVM backend blocks at the
# kernel; the audit gate already rejects network imports for deterministic
# plugins) — see the "honest limit" note in the plan.
_NET_BLOCK = (
    "import socket as __lf_socket\n"
    "def __lf_no_net(*a, **k):\n"
    "    raise OSError(\"network disabled: this plugin's egress is not allowlisted\")\n"
    "__lf_socket.socket = __lf_no_net\n"
    "__lf_socket.create_connection = __lf_no_net\n"
)


@dataclass
class PluginResult:
    ok: bool
    slug: str
    entry_point: str
    output: Optional[Dict[str, Any]] = None
    error: Optional[str] = None
    logs: str = ""
    executor: Optional[str] = None
    duration_ms: Optional[int] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "ok": self.ok,
            "slug": self.slug,
            "entry_point": self.entry_point,
            "output": self.output,
            "error": self.error,
            "executor": self.executor,
            "duration_ms": self.duration_ms,
        }


def _run_coro(coro):
    """Run an async coroutine from sync code, even inside a running loop."""
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(coro)
    # A loop is already running (e.g. inside an async graph node): run in a thread.
    box: Dict[str, Any] = {}

    def _worker():
        box["result"] = asyncio.run(coro)

    t = threading.Thread(target=_worker, daemon=True)
    t.start()
    t.join()
    return box.get("result")


def _select_executor(prefer: Optional[str] = None):
    """Return (executor, name). E2B if keyed and not forced local, else local."""
    from modules.mcp_servers.terminal.executors.local_sandbox import LocalSandboxExecutor

    if prefer != "local" and os.getenv("E2B_API_KEY"):
        try:
            from modules.mcp_servers.terminal.executors.e2b_sandbox import (
                E2BSandboxExecutor,
            )

            ex = E2BSandboxExecutor()
            if ex.is_available:
                return ex, "e2b_sandbox"
        except Exception as exc:  # pragma: no cover - defensive
            logger.debug("[PLUGIN_RUNTIME] E2B unavailable, falling back to local: %s", exc)
    return LocalSandboxExecutor(), "local_sandbox"


def _build_script(source: str, entry_point: str, typed_input: Dict[str, Any], *, block_network: bool) -> str:
    """Plugin source + an appended harness that calls the entry point on the input.

    The harness is appended (not prepended) so a ``from __future__`` at the top of
    the plugin source stays legal. Input is embedded as a JSON string parsed with
    ``json.loads`` (never eval'd).
    """
    input_json = json.dumps(typed_input)
    parts = [
        source,
        "\n\n# --- plugin runtime harness (appended by PluginRuntime) ---\n",
        "import json as __lf_json\n",
    ]
    if block_network:
        parts.append(_NET_BLOCK)
    parts.append(f"__lf_input = __lf_json.loads({input_json!r})\n")
    parts.append("try:\n")
    parts.append(f"    __lf_out = {entry_point}(**__lf_input)\n")
    parts.append(f"    print({_OK!r} + __lf_json.dumps(__lf_out))\n")
    parts.append("except Exception as __lf_e:\n")
    parts.append(
        f"    print({_ERR!r} + __lf_json.dumps("
        "{\"error\": type(__lf_e).__name__ + \": \" + str(__lf_e)}))\n"
    )
    return "".join(parts)


def _parse_stdout(stdout: str):
    """Return (output_dict, error_str). Scans for the harness sentinel line."""
    for line in (stdout or "").splitlines():
        if line.startswith(_OK):
            try:
                return json.loads(line[len(_OK):]), None
            except Exception as exc:
                return None, f"unparseable plugin output: {exc}"
        if line.startswith(_ERR):
            try:
                payload = json.loads(line[len(_ERR):])
                return None, f"plugin raised: {payload.get('error')}"
            except Exception:
                return None, "plugin raised an error"
    return None, "no plugin result on stdout"


def _validate_output(output: Any, schema: Optional[Dict[str, Any]]):
    """Validate output against the entry point's output_schema. (ok, error)."""
    if not schema:
        return True, None
    try:
        import jsonschema  # type: ignore

        jsonschema.validate(output, schema)
        return True, None
    except ImportError:
        # Light fallback: object type + required keys present.
        if schema.get("type") == "object":
            if not isinstance(output, dict):
                return False, "output is not an object"
            missing = [k for k in schema.get("required", []) if k not in output]
            if missing:
                return False, f"output missing required keys: {missing}"
        return True, None
    except Exception as exc:  # jsonschema.ValidationError
        return False, f"output_schema violation: {getattr(exc, 'message', str(exc))}"


class PluginRuntime:
    """Invoke approved plugin entry points in a sandbox."""

    def __init__(self, db, plugins_root: Optional[str] = None):
        self.db = db
        self.plugins_root = Path(plugins_root or _PLUGINS_ROOT)

    def invoke(
        self,
        slug: str,
        entry_point: str,
        typed_input: Dict[str, Any],
        *,
        ecosystem_id: Optional[int] = None,
        prefer_executor: Optional[str] = None,
    ) -> PluginResult:
        from sqlalchemy import or_

        from modules.models import TenantPlugin

        q = self.db.query(TenantPlugin).filter(TenantPlugin.slug == slug)
        if ecosystem_id is None:
            row = q.filter(TenantPlugin.ecosystem_id.is_(None)).first()
        else:
            # Prefer an ecosystem-scoped plugin; fall back to a platform-shipped
            # one (ecosystem_id IS NULL cascades to every ecosystem, like platform
            # agents do).
            rows = q.filter(
                or_(
                    TenantPlugin.ecosystem_id == ecosystem_id,
                    TenantPlugin.ecosystem_id.is_(None),
                )
            ).all()
            row = (
                next((r for r in rows if r.ecosystem_id == ecosystem_id), None)
                or next((r for r in rows if r.ecosystem_id is None), None)
            )
        if row is None:
            return PluginResult(False, slug, entry_point, error="plugin_not_found")
        if row.approval_state != "approved":
            return PluginResult(False, slug, entry_point, error=f"not_approved:{row.approval_state}")
        if not row.is_active:
            return PluginResult(False, slug, entry_point, error=f"disabled:{row.disabled_by or 'unknown'}")

        ep = next((e for e in (row.entry_points or []) if e.get("name") == entry_point), None)
        if ep is None:
            return PluginResult(False, slug, entry_point, error="unknown_entry_point")

        source, err = self._load_verified_source(row)
        if err:
            return PluginResult(False, slug, entry_point, error=err)

        block_network = not (row.egress_allowlist or [])
        script = _build_script(source, entry_point, typed_input, block_network=block_network)

        limits = row.limits or {}
        timeout = int(limits.get("timeout_seconds", 10))
        memory_mb = int(limits.get("memory_mb", 256))

        # --- Phase 4 governance: risk tier + per-ecosystem quota ---
        from modules.services.plugin_quota_service import (
            PluginQuotaService,
            classify_risk_tier,
        )

        risk_tier = classify_risk_tier(row)
        if risk_tier == "human":
            self._log_blocked(row, entry_point, risk_tier, "requires_human_approval")
            return PluginResult(
                False, slug, entry_point,
                error="execution blocked: this plugin's risk tier requires human approval",
            )
        quota = PluginQuotaService(self.db, ecosystem_id).check()
        if not quota.allowed:
            self._log_blocked(row, entry_point, risk_tier, quota.reason)
            return PluginResult(False, slug, entry_point, error=f"quota_exceeded: {quota.reason}")
        exec_id = self._log_start(row, entry_point, risk_tier)

        executor, name = _select_executor(prefer_executor)
        executor.config["memory_mb"] = memory_mb

        from modules.mcp_servers.terminal.executors.base import ExecutionRequest, ExecutionTier

        req = ExecutionRequest(
            command=script,
            tier=ExecutionTier.AUTO,
            timeout_seconds=timeout,
            ecosystem_id=ecosystem_id,
        )
        try:
            result = _run_coro(executor.execute(req))
        except Exception as exc:
            self._log_finish(exec_id, "failed", None, name, str(exc))
            return PluginResult(False, slug, entry_point, error=f"dispatch_failed: {exc}", executor=name)
        if result is None:
            self._log_finish(exec_id, "failed", None, name, "executor_returned_nothing")
            return PluginResult(False, slug, entry_point, error="executor_returned_nothing", executor=name)

        duration = getattr(result, "duration_ms", None)
        logs = (getattr(result, "stderr", "") or "")[:2000]
        # The sandbox has run — record the outcome. (Parse/validate below are
        # contract checks, not execution failures.)
        _ok = bool(getattr(result, "success", False))
        self._log_finish(
            exec_id,
            "completed" if _ok else "failed",
            duration, name,
            None if _ok else (getattr(result, "error", None) or getattr(result, "stderr", None)),
        )

        if getattr(result, "status", None) is not None and result.status.value == "timeout":
            return PluginResult(False, slug, entry_point, error=result.error or "timeout",
                                logs=logs, executor=name, duration_ms=duration)

        output, perr = _parse_stdout(getattr(result, "stdout", "") or "")
        if perr:
            base = result.error or result.stderr or perr
            return PluginResult(False, slug, entry_point, error=f"{perr}" if output is None and not result.error else base,
                                logs=logs, executor=name, duration_ms=duration)

        ok, verr = _validate_output(output, ep.get("output_schema"))
        if not ok:
            return PluginResult(False, slug, entry_point, output=output, error=verr,
                                logs=logs, executor=name, duration_ms=duration)

        return PluginResult(True, slug, entry_point, output=output,
                            logs=logs, executor=name, duration_ms=duration)

    def _candidate_dirs(self, row) -> List[Path]:
        """Where a plugin's package may live, most-specific first.

        Tenant-uploaded plugins land under the writable uploads root
        (``LF_TENANT_PLUGINS_ROOT``, ecosystem-scoped); seeded/platform plugins
        live under ``plugins_root`` (the repo seed tree). The runtime checks both.
        """
        cands: List[Path] = []
        tenant_root = Path(os.environ.get("LF_TENANT_PLUGINS_ROOT", "data/uploads/plugins"))
        if getattr(row, "ecosystem_id", None) is not None:
            cands.append(tenant_root / f"ecosystem_{row.ecosystem_id}" / row.slug)
        cands.append(tenant_root / row.slug)
        cands.append(self.plugins_root / row.slug)
        return cands

    def _load_verified_source(self, row) -> "tuple[str, Optional[str]]":
        """Read plugin source from disk and verify it matches the audited checksum."""
        from modules.import_package.reader import PluginPackageReader
        from modules.services.entity_management.plugin_service import PluginService

        pkg_dir = next(
            (d for d in self._candidate_dirs(row) if (d / "manifest.json").exists()),
            None,
        )
        if pkg_dir is None:
            return "", f"plugin package not found on disk for {row.slug!r}"
        try:
            reader = PluginPackageReader(str(pkg_dir))
            sources = reader.read_source()
        except Exception as exc:
            return "", f"could not read plugin source: {exc}"
        if not sources:
            return "", "plugin has no readable source files"

        if row.source_checksum:
            disk_checksum = PluginService._checksum(sources)
            if disk_checksum != row.source_checksum:
                return "", "source checksum mismatch (plugin code changed since audit)"

        # Concatenate declared source files in manifest order (single-file plugins
        # are the supported Phase-2 case; multi-file with cross-imports is later).
        ordered: List[str] = [s for s in reader.manifest.source_files if s in sources]
        combined = "\n\n".join(sources[s] for s in (ordered or sorted(sources)))
        return combined, None

    # ------------------------------------------------------------------
    # execution log (backs quotas + oversight) — isolated sessions so the
    # log is durable and independent of the caller's transaction.
    # ------------------------------------------------------------------

    def _log_start(self, row, entry_point: str, risk_tier: str) -> Optional[int]:
        try:
            from modules.database import SessionLocal
            from modules.models import PluginExecution

            s = SessionLocal()
            try:
                ex = PluginExecution(
                    plugin_id=row.id, ecosystem_id=row.ecosystem_id, slug=row.slug,
                    entry_point=entry_point, status="running", risk_tier=risk_tier,
                )
                s.add(ex)
                s.commit()
                return ex.id
            finally:
                s.close()
        except Exception as exc:  # never let logging break an execution
            logger.debug("[PLUGIN_RUNTIME] exec-log start failed: %s", exc)
            return None

    def _log_finish(self, exec_id, status: str, duration_ms, executor, error) -> None:
        if exec_id is None:
            return
        try:
            from modules.database import SessionLocal
            from modules.models import PluginExecution

            s = SessionLocal()
            try:
                ex = s.query(PluginExecution).filter_by(id=exec_id).first()
                if ex is not None:
                    ex.status = status
                    ex.duration_ms = duration_ms
                    ex.executor = executor
                    ex.error = (str(error)[:1000] if error else None)
                    ex.completed_at = datetime.now(timezone.utc)
                    s.commit()
            finally:
                s.close()
        except Exception as exc:
            logger.debug("[PLUGIN_RUNTIME] exec-log finish failed: %s", exc)

    def _log_blocked(self, row, entry_point: str, risk_tier: str, reason) -> None:
        try:
            from modules.database import SessionLocal
            from modules.models import PluginExecution

            s = SessionLocal()
            try:
                s.add(PluginExecution(
                    plugin_id=row.id, ecosystem_id=row.ecosystem_id, slug=row.slug,
                    entry_point=entry_point, status="blocked", risk_tier=risk_tier,
                    error=(str(reason)[:1000] if reason else None),
                    completed_at=datetime.now(timezone.utc),
                ))
                s.commit()
            finally:
                s.close()
        except Exception as exc:
            logger.debug("[PLUGIN_RUNTIME] exec-log blocked failed: %s", exc)


# ---------------------------------------------------------------------------
# Event hooks — fire plugins on domain events
# ---------------------------------------------------------------------------


def dispatch_plugin_event(
    db,
    ecosystem_id: Optional[int],
    event_name: str,
    payload: Dict[str, Any],
    *,
    plugins_root: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """Invoke every approved plugin bound to ``event_name`` (fire-and-forget).

    A plugin binds to an event by declaring an entry point whose ``hook`` is
    ``"event"`` and whose ``name`` is the event (e.g. ``on_post_created``). The
    dispatcher finds those among the ecosystem's (and platform-shipped) approved,
    active plugins and runs each with ``payload`` as the typed input. Never
    raises into the caller — a plugin failure must not break the domain action.
    See docs/plans/TENANT_PLUGIN_SYSTEM.md §3.
    """
    from sqlalchemy import or_

    from modules.models import TenantPlugin

    results: List[Dict[str, Any]] = []
    try:
        rows = (
            db.query(TenantPlugin)
            .filter(
                TenantPlugin.approval_state == "approved",
                TenantPlugin.is_active == True,  # noqa: E712
                or_(
                    TenantPlugin.ecosystem_id == ecosystem_id,
                    TenantPlugin.ecosystem_id.is_(None),
                ),
            )
            .all()
        )
    except Exception as exc:  # pragma: no cover - defensive
        logger.debug("[PLUGIN_EVENT] query failed for %s: %s", event_name, exc)
        return results

    runtime = PluginRuntime(db, plugins_root=plugins_root)
    for row in rows:
        for ep in (row.entry_points or []):
            if ep.get("hook") == "event" and ep.get("name") == event_name:
                try:
                    res = runtime.invoke(row.slug, event_name, payload, ecosystem_id=ecosystem_id)
                    results.append({"slug": row.slug, "ok": res.ok, "error": res.error})
                except Exception as exc:  # never break the domain action
                    logger.warning(
                        "[PLUGIN_EVENT] %s.%s failed: %s", row.slug, event_name, exc
                    )
                    results.append({"slug": row.slug, "ok": False, "error": str(exc)})
    return results
