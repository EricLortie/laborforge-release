"""
Seed eval datasets from YAML files in imports/packages/platform/evals/.

Called during platform reset to populate the eval_datasets and
eval_test_cases tables from the bundled YAML definitions.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, Dict, List

import yaml
from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)

EVALS_DIR = Path("imports/packages/platform/evals")


def seed_eval_datasets(db: Session) -> Dict[str, Any]:
    """Seed eval datasets from YAML files.

    Creates or updates datasets and their test cases. Existing datasets
    with matching slugs are updated; test cases are replaced.

    Returns:
        Dict with created, updated, errors counts.
    """
    from modules.models import EvalDataset, EvalTestCase

    if not EVALS_DIR.exists():
        logger.info("No evals directory found at %s, skipping", EVALS_DIR)
        return {"created": 0, "updated": 0, "errors": 0}

    created = 0
    updated = 0
    errors = 0

    for yaml_file in sorted(EVALS_DIR.glob("*.yaml")):
        try:
            with open(yaml_file, "r", encoding="utf-8") as f:
                data = yaml.safe_load(f)

            if not data or not data.get("slug"):
                logger.warning("Skipping %s: no slug", yaml_file.name)
                continue

            slug = data["slug"]
            existing = db.query(EvalDataset).filter(EvalDataset.slug == slug).first()

            if existing:
                # Update existing dataset
                existing.name = data.get("name", existing.name)
                existing.description = data.get("description", existing.description)
                existing.agent_slug = data.get("agent_slug", existing.agent_slug)
                existing.rubric = data.get("rubric", existing.rubric)
                existing.tags = data.get("tags", existing.tags)
                dataset = existing
                updated += 1
            else:
                # Create new dataset
                dataset = EvalDataset(
                    slug=slug,
                    name=data.get("name", slug),
                    description=data.get("description"),
                    agent_slug=data.get("agent_slug"),
                    rubric=data.get("rubric"),
                    tags=data.get("tags"),
                    source="seed",
                )
                db.add(dataset)
                db.flush()
                created += 1

            # UPSERT test cases by (dataset_id, name) rather than
            # delete-and-recreate. The previous implementation's
            # wholesale DELETE cascaded through eval_results.test_case_id
            # FK, destroying every EvalResult for the dataset on any
            # re-seed — which in turn wiped the baseline_run_id target
            # for regression detection. Editing ANY case in a YAML was
            # enough to drop every baseline for that dataset.
            #
            # New behavior:
            #   - Match existing test cases by (dataset_id, name).
            #   - Update mutable fields in place, preserving the test
            #     case ID so eval_results FKs stay valid.
            #   - Insert new test cases that don't yet exist.
            #   - Delete ONLY test cases that no longer appear in the
            #     YAML (by name).
            existing_cases = {
                tc.name: tc
                for tc in db.query(EvalTestCase)
                .filter(EvalTestCase.dataset_id == dataset.id)
                .all()
            }
            yaml_case_names: set = set()

            for i, tc_data in enumerate(data.get("test_cases", [])):
                name = tc_data.get("name", f"case-{i}")
                yaml_case_names.add(name)
                tc = existing_cases.get(name)
                if tc is not None:
                    # Update in place — preserves id, preserves FKs.
                    tc.input_text = tc_data.get("input_text", "")
                    tc.expected_behavior = tc_data.get("expected_behavior", "")
                    tc.expected_keywords = tc_data.get("expected_keywords")
                    tc.expected_tool_calls = tc_data.get("expected_tool_calls")
                    tc.setup = tc_data.get("setup")
                    tc.teardown = tc_data.get("teardown")
                    tc.difficulty = tc_data.get("difficulty")
                    tc.tags = tc_data.get("tags")
                    tc.order_index = i
                    tc.is_active = True
                else:
                    tc = EvalTestCase(
                        dataset_id=dataset.id,
                        name=name,
                        input_text=tc_data.get("input_text", ""),
                        expected_behavior=tc_data.get("expected_behavior", ""),
                        expected_keywords=tc_data.get("expected_keywords"),
                        expected_tool_calls=tc_data.get("expected_tool_calls"),
                        setup=tc_data.get("setup"),
                        teardown=tc_data.get("teardown"),
                        difficulty=tc_data.get("difficulty"),
                        tags=tc_data.get("tags"),
                        order_index=i,
                    )
                    db.add(tc)

            # Only drop cases that were removed from the YAML. Their
            # results DO cascade — which is correct, those cases no
            # longer exist so their historical results are orphans.
            removed = [
                tc for name, tc in existing_cases.items()
                if name not in yaml_case_names
            ]
            for tc in removed:
                db.delete(tc)

            logger.info(
                "Eval dataset '%s': %s with %d test cases (%d removed)",
                slug,
                "updated" if existing else "created",
                len(data.get("test_cases", [])),
                len(removed),
            )

        except Exception as e:
            logger.exception("Failed to seed eval dataset from %s: %e", yaml_file.name, e)
            errors += 1

    db.commit()
    logger.info("Eval seed complete: %d created, %d updated, %d errors", created, updated, errors)
    return {"created": created, "updated": updated, "errors": errors}
