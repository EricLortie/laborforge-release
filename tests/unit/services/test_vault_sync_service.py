from types import SimpleNamespace

from modules.services.content_vector_service import ContentVectorService
from modules.services.vault_sync_service import _sanitize_vault_filename
from modules.tasks.rag_tasks import _get_rag_processing_filename


def test_sanitize_vault_filename_replaces_path_separators():
    assert _sanitize_vault_filename("research/extended-reality-map.md") == "research__extended-reality-map.md"


def test_sanitize_vault_filename_preserves_extension():
    assert _sanitize_vault_filename("signals/recursion-beacon.md").endswith(".md")


def test_rag_processing_filename_sanitizes_knowledge_vault_paths():
    content = SimpleNamespace(filename="research/extended-reality-map.md", category="knowledge_vault")
    assert _get_rag_processing_filename(content) == "research__extended-reality-map.md"


def test_content_vector_service_processing_filename_sanitizes_knowledge_vault_paths():
    service = ContentVectorService(db=None, ecosystem_id=1)
    content = SimpleNamespace(filename="research/extended-reality-map.md", category="knowledge_vault")
    assert service._get_processing_filename(content) == "research__extended-reality-map.md"
