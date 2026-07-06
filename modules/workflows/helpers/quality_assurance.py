"""
Content Quality Assurance Workflow Helpers

Functions to support automated content QA including style checks,
fact verification, and policy compliance.
"""

import logging
import re
from typing import Dict, Any, List, Optional
from datetime import datetime, timezone

logger = logging.getLogger(__name__)


class QACheckType:
    GRAMMAR = "grammar"
    STYLE = "style"
    FACTS = "facts"
    POLICY = "policy"
    PLAGIARISM = "plagiarism"
    SEO = "seo"
    ACCESSIBILITY = "accessibility"


class QAResult:
    PASS = "pass"
    WARN = "warn"
    FAIL = "fail"


def run_basic_quality_checks(
    content: str,
    content_type: str = "document",
    **kwargs,
) -> Dict[str, Any]:
    """
    Run basic quality checks on content.

    These are heuristic checks - agent-based verification recommended.

    Args:
        content: Content to check
        content_type: Type of content

    Returns:
        Dict with check results
    """
    checks = []

    # Length check
    word_count = len(content.split())
    char_count = len(content)

    if word_count < 50:
        checks.append({
            "check": "length",
            "result": QAResult.WARN,
            "message": f"Content is short ({word_count} words)",
            "details": {"word_count": word_count},
        })
    else:
        checks.append({
            "check": "length",
            "result": QAResult.PASS,
            "message": f"Content length acceptable ({word_count} words)",
            "details": {"word_count": word_count},
        })

    # Structure check (headers, paragraphs)
    has_headers = bool(re.search(r'^#{1,6}\s+', content, re.MULTILINE))
    paragraph_count = len(re.split(r'\n\n+', content))

    if word_count > 500 and not has_headers:
        checks.append({
            "check": "structure",
            "result": QAResult.WARN,
            "message": "Long content without headers may be hard to read",
            "details": {"has_headers": has_headers, "paragraphs": paragraph_count},
        })
    else:
        checks.append({
            "check": "structure",
            "result": QAResult.PASS,
            "message": "Content structure is acceptable",
            "details": {"has_headers": has_headers, "paragraphs": paragraph_count},
        })

    # Basic grammar indicators
    # Check for common issues
    double_spaces = len(re.findall(r'  +', content))
    missing_caps = len(re.findall(r'[.!?]\s+[a-z]', content))
    repeated_words = len(re.findall(r'\b(\w+)\s+\1\b', content, re.IGNORECASE))

    grammar_issues = double_spaces + missing_caps + repeated_words
    if grammar_issues > 5:
        checks.append({
            "check": "grammar_basic",
            "result": QAResult.WARN,
            "message": f"Found {grammar_issues} potential grammar issues",
            "details": {
                "double_spaces": double_spaces,
                "missing_caps": missing_caps,
                "repeated_words": repeated_words,
            },
        })
    else:
        checks.append({
            "check": "grammar_basic",
            "result": QAResult.PASS,
            "message": "No obvious grammar issues detected",
            "details": {"issues_found": grammar_issues},
        })

    # Readability estimate (simple Flesch-like)
    sentences = len(re.split(r'[.!?]+', content))
    if sentences > 0:
        avg_words_per_sentence = word_count / sentences
        if avg_words_per_sentence > 25:
            checks.append({
                "check": "readability",
                "result": QAResult.WARN,
                "message": f"Sentences may be too long (avg {avg_words_per_sentence:.1f} words)",
                "details": {"avg_sentence_length": avg_words_per_sentence},
            })
        else:
            checks.append({
                "check": "readability",
                "result": QAResult.PASS,
                "message": f"Readability is good (avg {avg_words_per_sentence:.1f} words/sentence)",
                "details": {"avg_sentence_length": avg_words_per_sentence},
            })

    # Overall result
    fail_count = sum(1 for c in checks if c["result"] == QAResult.FAIL)
    warn_count = sum(1 for c in checks if c["result"] == QAResult.WARN)

    if fail_count > 0:
        overall = QAResult.FAIL
    elif warn_count > 2:
        overall = QAResult.WARN
    else:
        overall = QAResult.PASS

    return {
        "checks": checks,
        "overall_result": overall,
        "pass_count": sum(1 for c in checks if c["result"] == QAResult.PASS),
        "warn_count": warn_count,
        "fail_count": fail_count,
        "total_checks": len(checks),
    }


def check_against_guidelines(
    content: str,
    guidelines: List[Dict[str, Any]],
    **kwargs,
) -> Dict[str, Any]:
    """
    Check content against specific guidelines.

    Args:
        content: Content to check
        guidelines: List of guideline rules to check

    Returns:
        Dict with guideline compliance results
    """
    results = []
    content_lower = content.lower()

    for guideline in guidelines:
        rule_type = guideline.get("type", "keyword")
        rule_name = guideline.get("name", "Unknown rule")

        if rule_type == "must_include":
            # Content must include certain keywords
            keywords = guideline.get("keywords", [])
            found = [kw for kw in keywords if kw.lower() in content_lower]
            missing = [kw for kw in keywords if kw.lower() not in content_lower]

            if missing:
                results.append({
                    "rule": rule_name,
                    "result": QAResult.FAIL,
                    "message": f"Missing required keywords: {', '.join(missing)}",
                })
            else:
                results.append({
                    "rule": rule_name,
                    "result": QAResult.PASS,
                    "message": "All required keywords present",
                })

        elif rule_type == "must_not_include":
            # Content must not include certain keywords
            forbidden = guideline.get("keywords", [])
            found = [kw for kw in forbidden if kw.lower() in content_lower]

            if found:
                results.append({
                    "rule": rule_name,
                    "result": QAResult.FAIL,
                    "message": f"Contains forbidden terms: {', '.join(found)}",
                })
            else:
                results.append({
                    "rule": rule_name,
                    "result": QAResult.PASS,
                    "message": "No forbidden terms found",
                })

        elif rule_type == "min_length":
            min_words = guideline.get("min_words", 100)
            word_count = len(content.split())

            if word_count < min_words:
                results.append({
                    "rule": rule_name,
                    "result": QAResult.FAIL,
                    "message": f"Content too short ({word_count} < {min_words} words)",
                })
            else:
                results.append({
                    "rule": rule_name,
                    "result": QAResult.PASS,
                    "message": f"Content meets minimum length ({word_count} words)",
                })

        elif rule_type == "max_length":
            max_words = guideline.get("max_words", 5000)
            word_count = len(content.split())

            if word_count > max_words:
                results.append({
                    "rule": rule_name,
                    "result": QAResult.FAIL,
                    "message": f"Content too long ({word_count} > {max_words} words)",
                })
            else:
                results.append({
                    "rule": rule_name,
                    "result": QAResult.PASS,
                    "message": f"Content within length limit ({word_count} words)",
                })

    # Calculate compliance score
    total = len(results)
    passed = sum(1 for r in results if r["result"] == QAResult.PASS)
    compliance_score = (passed / total * 100) if total > 0 else 100

    return {
        "results": results,
        "compliance_score": round(compliance_score, 1),
        "rules_checked": total,
        "rules_passed": passed,
        "rules_failed": total - passed,
    }


def aggregate_qa_results(
    basic_checks: Dict[str, Any],
    guideline_checks: Optional[Dict[str, Any]] = None,
    agent_review: Optional[Dict[str, Any]] = None,
    **kwargs,
) -> Dict[str, Any]:
    """
    Aggregate QA results from multiple sources.

    Args:
        basic_checks: Results from run_basic_quality_checks
        guideline_checks: Results from check_against_guidelines
        agent_review: Optional agent-performed review

    Returns:
        Dict with aggregated QA verdict
    """
    all_issues = []
    all_passes = []

    # Collect from basic checks
    for check in basic_checks.get("checks", []):
        if check["result"] == QAResult.PASS:
            all_passes.append(check)
        else:
            all_issues.append(check)

    # Collect from guideline checks
    if guideline_checks:
        for result in guideline_checks.get("results", []):
            if result["result"] == QAResult.PASS:
                all_passes.append(result)
            else:
                all_issues.append(result)

    # Include agent review
    if agent_review:
        if agent_review.get("approved"):
            all_passes.append({
                "check": "agent_review",
                "result": QAResult.PASS,
                "message": agent_review.get("summary", "Agent approved"),
            })
        else:
            all_issues.append({
                "check": "agent_review",
                "result": QAResult.FAIL,
                "message": agent_review.get("summary", "Agent flagged issues"),
                "details": agent_review.get("issues", []),
            })

    # Determine overall verdict
    fail_count = sum(1 for i in all_issues if i.get("result") == QAResult.FAIL)
    warn_count = sum(1 for i in all_issues if i.get("result") == QAResult.WARN)

    if fail_count > 0:
        verdict = "reject"
        action = "Return for revision with feedback"
    elif warn_count > 3:
        verdict = "review"
        action = "Requires human review before publishing"
    elif warn_count > 0:
        verdict = "approve_with_notes"
        action = "Can publish with minor improvements suggested"
    else:
        verdict = "approve"
        action = "Ready for publishing"

    return {
        "verdict": verdict,
        "action": action,
        "total_checks": len(all_passes) + len(all_issues),
        "passed": len(all_passes),
        "issues": len(all_issues),
        "fail_count": fail_count,
        "warn_count": warn_count,
        "issue_details": all_issues[:10],  # Limit to top 10
        "checked_at": datetime.now(timezone.utc).isoformat(),
    }


# ============================================================================
# Workflow-callable functions
# ============================================================================

def workflow_basic_qa(
    content: str,
    content_type: str = "document",
    **kwargs,
) -> Dict[str, Any]:
    """Workflow-callable wrapper for basic quality checks."""
    return run_basic_quality_checks(content=content, content_type=content_type)


def workflow_guideline_qa(
    content: str,
    guidelines: List[Dict[str, Any]],
    **kwargs,
) -> Dict[str, Any]:
    """Workflow-callable wrapper for guideline checks."""
    return check_against_guidelines(content=content, guidelines=guidelines)


def workflow_aggregate_qa(
    basic_checks: Dict[str, Any],
    guideline_checks: Optional[Dict[str, Any]] = None,
    agent_review: Optional[Dict[str, Any]] = None,
    **kwargs,
) -> Dict[str, Any]:
    """Workflow-callable wrapper for QA aggregation."""
    return aggregate_qa_results(
        basic_checks=basic_checks,
        guideline_checks=guideline_checks,
        agent_review=agent_review,
    )
