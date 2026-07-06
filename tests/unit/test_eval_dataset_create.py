"""Unit tests for EvalDataset creation (modules/evals/datasets.py + admin tool)."""

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from modules.evals.datasets import create_dataset


class TestCreateDatasetFunction:
    def _db(self, existing=None):
        db = MagicMock()
        db.query.return_value.filter.return_value.first.return_value = existing
        return db

    def test_requires_slug_and_name(self):
        with pytest.raises(ValueError):
            create_dataset(self._db(), slug="", name="X")
        with pytest.raises(ValueError):
            create_dataset(self._db(), slug="x", name="")

    def test_duplicate_slug_raises(self):
        db = self._db(existing=SimpleNamespace(id=1))
        with pytest.raises(ValueError, match="already exists"):
            create_dataset(db, slug="suite", name="Suite")

    def test_creates_with_agent_source(self):
        db = self._db()
        create_dataset(
            db, slug="agent-suite", name="Agent Suite",
            agent_slug="guard", ecosystem_id=1, tags=["regression"],
        )
        added = db.add.call_args[0][0]
        assert added.slug == "agent-suite"
        assert added.source == "agent"
        assert added.agent_slug == "guard"
        assert added.tags == ["regression"]
        assert added.created_by_user_id is None
        db.commit.assert_called_once()


class TestCreateEvalDatasetTool:
    @pytest.fixture
    def host(self):
        from modules.mcp_servers.admin.tools.eval_tools import EvalToolsMixin

        class _Host(EvalToolsMixin):
            pass

        return _Host()

    @pytest.mark.asyncio
    async def test_success_with_promote_hint(self, host):
        dataset = SimpleNamespace(id=9, slug="suite", name="Suite", source="agent")
        with patch("modules.database.SessionLocal", return_value=MagicMock()), \
             patch("modules.evals.datasets.create_dataset", return_value=dataset) as create:
            result = await host._create_eval_dataset(
                slug="suite", name="Suite", agent_slug="guard", agent_id=3,
            )
        assert result["status"] == "success"
        assert result["dataset_id"] == 9
        assert "promote_to_eval" in result["next_steps"]
        assert create.call_args.kwargs["source"] == "agent"

    @pytest.mark.asyncio
    async def test_duplicate_surfaces_as_error(self, host):
        with patch("modules.database.SessionLocal", return_value=MagicMock()), \
             patch(
                 "modules.evals.datasets.create_dataset",
                 side_effect=ValueError("Dataset 'suite' already exists"),
             ):
            result = await host._create_eval_dataset(slug="suite", name="Suite")
        assert result["status"] == "error"
        assert "already exists" in result["error"]
