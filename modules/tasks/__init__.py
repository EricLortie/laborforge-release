"""
LaborForge Celery Tasks

Background task modules for distributed processing:
- rag_tasks: Document vectorization and RAG processing
- summary_tasks: Document and conversation summarization
- email_tasks: Email sending and polling
- memory_tasks: Memory extraction and consolidation
- dashboard_tasks: Dashboard snapshot generation
- federation_tasks: Federation peer health monitoring
- scheduled_tasks: Universal executor for all scheduled tasks
"""

# Import all task modules to register them with Celery
from modules.tasks import rag_tasks
from modules.tasks import summary_tasks
from modules.tasks import email_tasks
from modules.tasks import memory_tasks
from modules.tasks import dashboard_tasks
from modules.tasks import federation_tasks
from modules.tasks import scheduled_tasks
from modules.tasks import summary_bootstrap_tasks

__all__ = [
    "rag_tasks",
    "summary_tasks",
    "summary_bootstrap_tasks",
    "email_tasks",
    "memory_tasks",
    "dashboard_tasks",
    "federation_tasks",
    "scheduled_tasks",
]
