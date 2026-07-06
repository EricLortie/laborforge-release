"""
Admin HTTP endpoints for the unified import package analyzer.

Exposes `modules/import_package/analyzer.py` via HTTP so the Go CLI, UI, and
external operators can invoke it. Superuser-only by convention — mounted under
the same admin router that gates other platform-configuration endpoints.
"""
from __future__ import annotations

import logging
from pathlib import Path
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel

from modules.api.auth import get_current_superuser
from modules.import_package.analyzer import (
    ANALYZER_VERSION,
    ImportAnalysisReport,
    analyze_imports,
)

logger = logging.getLogger(__name__)

router = APIRouter(
    prefix="/admin/packages",
    tags=["admin", "packages"],
    dependencies=[Depends(get_current_superuser)],
)


class AnalyzeResponse(BaseModel):
    analyzer_version: str
    verdict: Literal["pass", "escalate", "reject"]
    profile: Literal["seed", "strict"]
    root: str
    generated_at: str
    summary: dict
    packages: list
    cross_package_issues: list


@router.get("/analyze", response_model=AnalyzeResponse)
async def analyze(
    profile: Literal["seed", "strict"] = Query(
        "seed",
        description=(
            "'seed' for bundled platform packages (trusted, security findings "
            "are informational). 'strict' for untrusted external uploads."
        ),
    ),
    root: Optional[str] = Query(
        None,
        description=(
            "Override scan root. Defaults to imports/packages under the repo. "
            "Must be absolute or resolvable relative to the API working dir."
        ),
    ),
):
    """Run the unified analyzer and return the full report.

    Verdict semantics:
        - pass: safe to seed
        - escalate: warnings or risk in the ESCALATE band; review before seeding
        - reject: hard errors or risk >= AUTO_REJECT threshold; must fix first
    """
    try:
        root_path = Path(root) if root else None
        report: ImportAnalysisReport = analyze_imports(
            root=root_path, profile=profile
        )
        payload = report.to_dict()
        return AnalyzeResponse(
            analyzer_version=ANALYZER_VERSION,
            verdict=payload["verdict"],
            profile=payload["profile"],
            root=payload["root"],
            generated_at=payload["generated_at"],
            summary=payload["summary"],
            packages=payload["packages"],
            cross_package_issues=payload["cross_package_issues"],
        )
    except Exception as e:
        logger.exception("Import analyzer failed")
        raise HTTPException(
            status_code=500,
            detail=f"Analyzer crashed: {e}",
        )


@router.get("/analyze/summary")
async def analyze_summary(
    profile: Literal["seed", "strict"] = Query("seed"),
):
    """Lightweight variant returning only the verdict + summary (no per-package rows).

    Intended for UI badges / reset gate / Guard check-ins where the full
    per-package dump isn't needed.
    """
    try:
        report = analyze_imports(profile=profile)
        return {
            "analyzer_version": ANALYZER_VERSION,
            "verdict": report.verdict,
            "profile": report.profile,
            "generated_at": report.generated_at,
            "summary": report.summary,
        }
    except Exception as e:
        logger.exception("Import analyzer summary failed")
        raise HTTPException(status_code=500, detail=f"Analyzer crashed: {e}")
