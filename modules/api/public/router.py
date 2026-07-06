# modules/api/public/router.py
"""Composed public API router mounted at /api/public."""

from fastapi import APIRouter

from . import (
    activity,
    analytics_stats,
    capabilities,
    catalogs,
    chat,
    codebase_stats,
    collections,
    concepts,
    content,
    discovery,
    guest_api,
    integrations_audit,
    mcp_servers,
    metrics,
    status,
)

router = APIRouter(prefix="/api/public", tags=["public"])

router.include_router(status.router)
router.include_router(codebase_stats.router)
router.include_router(capabilities.router)
router.include_router(analytics_stats.router)
router.include_router(discovery.router)
router.include_router(content.router)
router.include_router(collections.router)
router.include_router(activity.router)
router.include_router(chat.router)
router.include_router(catalogs.router)
router.include_router(concepts.router)
router.include_router(guest_api.router)
router.include_router(mcp_servers.router)
router.include_router(metrics.router)
router.include_router(integrations_audit.router)
