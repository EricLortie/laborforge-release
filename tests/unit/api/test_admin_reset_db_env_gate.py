"""Tests for the /api/admin/reset_db production gate.

The endpoint drops every table and re-runs Alembic migrations — the
most destructive surface in the platform. Two layers of protection:

  1. Router-level dep `Depends(get_current_superuser)` on
     `modules/api/admin.py:70` blocks non-superusers (verified by curl
     returning 401 on every admin endpoint without a token). This was
     ALREADY in place; not what this test pins.

  2. Endpoint-level env gate: `get_current_environment() != "prod"`.
     The previous gate read `os.getenv("ENV", "dev")` — a non-canonical
     env var that the platform's seed/runtime config doesn't populate.
     Operator setting ONLY `LABORFORGE_ENV=prod` / `ENVIRONMENT=production`
     did not close the gate. This test pins that the canonical
     classifier is now what drives the check.

These are unit tests — we exercise the gate predicate by patching
`get_current_environment` and asserting the function raises 403 in
prod and proceeds (mocked) otherwise.
"""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest
from fastapi import HTTPException


class TestResetDbProdGate:
    """The env gate must refuse in prod and proceed in non-prod."""

    @pytest.mark.parametrize("env", ["local", "dev", "minimal", "admin_only"])
    def test_non_prod_envs_proceed(self, env):
        """Every non-prod env value should let the gate pass.

        We don't run the actual drop_all / alembic — just verify the
        gate doesn't raise. The downstream subprocess.run + drop_all
        calls are patched out.
        """
        from modules.api import admin as admin_mod

        # Patch every side effect downstream of the gate
        with patch("modules.mcp_environment_profiles.get_current_environment", return_value=env), \
             patch.object(admin_mod, "Base") as MockBase, \
             patch.object(admin_mod, "subprocess") as mock_subprocess:
            mock_subprocess.run = MagicMock()
            MockBase.metadata.drop_all = MagicMock()

            # The endpoint shape: user dep, no other args. Pass a mock user.
            result = admin_mod.reset_db(user=MagicMock(is_superuser=True))

        assert result == {"status": "ok", "message": "Database reset, migrated, and seeded."}

    def test_prod_env_raises_403(self):
        """Prod must raise HTTPException(403) before any side effect."""
        from modules.api import admin as admin_mod

        with patch("modules.mcp_environment_profiles.get_current_environment", return_value="prod"), \
             patch.object(admin_mod, "Base") as MockBase, \
             patch.object(admin_mod, "subprocess") as mock_subprocess:
            mock_subprocess.run = MagicMock()
            MockBase.metadata.drop_all = MagicMock()

            with pytest.raises(HTTPException) as excinfo:
                admin_mod.reset_db(user=MagicMock(is_superuser=True))

        assert excinfo.value.status_code == 403
        assert "prod" in excinfo.value.detail.lower()
        # Critical: drop_all was NEVER called — gate fires before any side effect
        MockBase.metadata.drop_all.assert_not_called()
        mock_subprocess.run.assert_not_called()
