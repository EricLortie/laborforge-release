"""Seeder-boundary regression tests for document access_level threading.

The seeder historically set only ``search_tier`` on seeded Content rows and
never ``access_level`` -- so every seeded document defaulted to
``access_level='inherit'`` and silently inherited its ecosystem's (often
public) visibility. That is exactly why the ``eric`` personal archive ended up
publicly discoverable.

These tests pin the ``index.json`` -> ``_process_document_for_rag`` hand-off:
``default_access_level`` plus per-document ``access_level`` overrides must
resolve (with validation) and reach the row-writer, while remaining
backward-compatible (default ``inherit``) when the field is absent.
"""

import json
from pathlib import Path
from unittest.mock import MagicMock, patch

from modules.yaml_seeder import YAMLSeeder


def _seeder():
    # Bypass __init__ -- it opens a real SessionLocal. The Ecosystem
    # primary-agent lookup only needs a truthy mock; _process_document_for_rag
    # is stubbed so no storage/DB work runs.
    seeder = YAMLSeeder.__new__(YAMLSeeder)
    seeder.db = MagicMock()
    seeder._process_document_for_rag = MagicMock()
    return seeder


def test_document_access_level_resolution_and_validation(tmp_path):
    documents_dir = tmp_path / "documents"
    documents_dir.mkdir()
    for name in ("pub.md", "priv.md", "bad.md"):
        (documents_dir / name).write_text(f"# {name}\n\nbody\n", encoding="utf-8")
    index = {
        "default_access_level": "members",
        "documents": [
            {"filename": "pub.md", "access_level": "inherit"},   # explicit public
            {"filename": "priv.md"},                             # inherits default
            {"filename": "bad.md", "access_level": "bogus"},     # invalid -> inherit
        ],
    }
    (documents_dir / "index.json").write_text(json.dumps(index), encoding="utf-8")
    sources = [str(documents_dir / n) for n in ("pub.md", "priv.md", "bad.md")]

    seeder = _seeder()
    with patch(
        "modules.batch_importers.document_importer.DocumentBatchImporter"
    ) as importer_cls:
        importer_cls.return_value.scan_directory.return_value = sources
        processed = seeder._process_ecosystem_documents(
            ecosystem_id=1, ecosystem_dir=tmp_path
        )

    assert processed == 3
    by_file = {
        Path(call.args[1]).name: call.kwargs["access_level"]
        for call in seeder._process_document_for_rag.call_args_list
    }
    assert by_file == {
        "pub.md": "inherit",     # explicit override stays public
        "priv.md": "members",    # inherits default_access_level
        "bad.md": "inherit",     # invalid value validated back to inherit
    }


def test_document_access_level_defaults_to_inherit_without_index(tmp_path):
    """No default_access_level in index.json -> backward-compatible 'inherit'."""
    documents_dir = tmp_path / "documents"
    documents_dir.mkdir()
    (documents_dir / "a.md").write_text("# a\n", encoding="utf-8")
    (documents_dir / "index.json").write_text(
        json.dumps({"documents": [{"filename": "a.md"}]}), encoding="utf-8"
    )
    sources = [str(documents_dir / "a.md")]

    seeder = _seeder()
    with patch(
        "modules.batch_importers.document_importer.DocumentBatchImporter"
    ) as importer_cls:
        importer_cls.return_value.scan_directory.return_value = sources
        seeder._process_ecosystem_documents(ecosystem_id=1, ecosystem_dir=tmp_path)

    call = seeder._process_document_for_rag.call_args
    assert call.kwargs["access_level"] == "inherit"
    assert call.kwargs["search_tier"] == "ecosystem"
