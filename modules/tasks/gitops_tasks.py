"""
GitOps Celery Tasks.

Background tasks for scheduled git synchronization and PR review.
"""

import asyncio
import logging
from datetime import datetime, timezone
from typing import Optional

from modules.celery_app import celery_app
from modules.database import SessionLocal

logger = logging.getLogger(__name__)


def _run_async(coro):
    """Run an async coroutine in a sync context."""
    try:
        loop = asyncio.get_event_loop()
        if loop.is_running():
            import concurrent.futures
            with concurrent.futures.ThreadPoolExecutor() as pool:
                future = pool.submit(asyncio.run, coro)
                return future.result()
        return loop.run_until_complete(coro)
    except RuntimeError:
        return asyncio.run(coro)


@celery_app.task(
    name="gitops.sync_scheduled",
    bind=True,
    max_retries=1,
    soft_time_limit=600,  # 10 minutes
    time_limit=660,       # 11 minutes hard limit
)
def sync_scheduled_git_sources(self):
    """
    Sync all git sources with scheduled sync policies.

    Called by Celery Beat hourly. Processes sources based on their
    sync_policy:
    - "hourly": Synced every hour
    - "daily": Synced once per day (at first run of the day)
    """
    from modules.models import GitSyncSource
    from modules.services.gitops_sync_service import GitOpsSyncService

    db = SessionLocal()
    try:
        current_hour = datetime.now(timezone.utc).hour

        # Find sources due for sync
        sources_to_sync = []

        # Hourly sources
        hourly_sources = db.query(GitSyncSource).filter(
            GitSyncSource.is_active == True,
            GitSyncSource.sync_policy == "hourly",
        ).all()
        sources_to_sync.extend(hourly_sources)

        # Daily sources (only sync at midnight UTC)
        if current_hour == 0:
            daily_sources = db.query(GitSyncSource).filter(
                GitSyncSource.is_active == True,
                GitSyncSource.sync_policy == "daily",
            ).all()
            sources_to_sync.extend(daily_sources)

        if not sources_to_sync:
            logger.debug("No git sources due for scheduled sync")
            return {
                "status": "success",
                "message": "No sources due for sync",
                "sources_synced": 0,
            }

        results = {
            "status": "success",
            "sources_synced": 0,
            "sources_failed": 0,
            "details": [],
        }

        service = GitOpsSyncService(db)

        for source in sources_to_sync:
            try:
                logger.info(f"Starting scheduled sync for git source: {source.slug}")

                sync_result = service.sync_source(
                    source_slug=source.slug,
                    trigger_type="scheduled",
                )

                results["details"].append({
                    "slug": source.slug,
                    "status": sync_result.get("status"),
                    "agents_created": sync_result.get("agents_created", 0),
                    "agents_updated": sync_result.get("agents_updated", 0),
                })

                if sync_result.get("status") in ("success", "partial"):
                    results["sources_synced"] += 1
                else:
                    results["sources_failed"] += 1

            except Exception as e:
                logger.error(f"Failed to sync git source {source.slug}: {e}")
                results["sources_failed"] += 1
                results["details"].append({
                    "slug": source.slug,
                    "status": "error",
                    "error": str(e),
                })

        if results["sources_failed"] > 0:
            results["status"] = "partial"

        logger.info(
            f"Scheduled git sync complete: "
            f"{results['sources_synced']} synced, {results['sources_failed']} failed"
        )

        return results

    except Exception as e:
        logger.error(f"Scheduled git sync task failed: {e}", exc_info=True)
        raise
    finally:
        db.close()


@celery_app.task(
    name="gitops.sync_single",
    bind=True,
    max_retries=2,
    soft_time_limit=300,  # 5 minutes
    time_limit=330,       # 5.5 minutes hard limit
)
def sync_git_source(self, source_slug: str, user_id: int = None):
    """
    Sync a single git source.

    Called manually or via webhook.

    Args:
        source_slug: Slug of the source to sync
        user_id: User ID that triggered the sync
    """
    from modules.services.gitops_sync_service import GitOpsSyncService

    db = SessionLocal()
    try:
        service = GitOpsSyncService(db, user_id=user_id)

        result = service.sync_source(
            source_slug=source_slug,
            trigger_type="manual",
        )

        logger.info(f"Manual git sync for {source_slug}: {result.get('status')}")

        return result

    except Exception as e:
        logger.error(f"Git sync task failed for {source_slug}: {e}", exc_info=True)
        raise
    finally:
        db.close()


@celery_app.task(
    name="gitops.check_pull_requests",
    bind=True,
    max_retries=1,
    soft_time_limit=300,  # 5 minutes
    time_limit=330,       # 5.5 minutes hard limit
)
def check_and_review_pull_requests(self):
    """
    Check for open pull requests on configured git sources and trigger agent reviews.

    Called by Celery Beat every 15 minutes. Processes sources with enable_pr_review=True.
    """
    from modules.models import GitSyncSource, GitPRReview, Agent
    from modules.providers.github import GitHub

    db = SessionLocal()
    try:
        # Find sources with PR review enabled
        sources = db.query(GitSyncSource).filter(
            GitSyncSource.is_active == True,
            GitSyncSource.enable_pr_review == True,
            GitSyncSource.pr_review_agent_id.isnot(None),
        ).all()

        if not sources:
            logger.debug("No git sources configured for PR review")
            return {
                "status": "success",
                "message": "No sources configured for PR review",
                "prs_reviewed": 0,
            }

        results = {
            "status": "success",
            "prs_found": 0,
            "prs_reviewed": 0,
            "prs_skipped": 0,
            "errors": [],
            "details": [],
        }

        for source in sources:
            try:
                # Extract owner/repo from repo_url
                repo_url = source.repo_url
                # Handle both https://github.com/owner/repo and git@github.com:owner/repo
                if "github.com" in repo_url:
                    parts = repo_url.rstrip("/").rstrip(".git")
                    if "github.com/" in parts:
                        owner_repo = parts.split("github.com/")[-1]
                    elif "github.com:" in parts:
                        owner_repo = parts.split("github.com:")[-1]
                    else:
                        logger.warning(f"Cannot parse GitHub URL: {repo_url}")
                        continue

                    if "/" not in owner_repo:
                        logger.warning(f"Invalid owner/repo format: {owner_repo}")
                        continue

                    owner, repo = owner_repo.split("/", 1)
                else:
                    logger.debug(f"Skipping non-GitHub source: {source.slug}")
                    continue

                # Get GitHub token from ecosystem credentials
                github_token = _get_github_token_for_source(db, source)
                if not github_token:
                    logger.warning(f"No GitHub token found for source: {source.slug}")
                    results["errors"].append({
                        "source": source.slug,
                        "error": "No GitHub token configured",
                    })
                    continue

                # Fetch open PRs
                async def fetch_prs():
                    async with GitHub(github_token, owner=owner, repo=repo) as gh:
                        return await gh.pull_requests.list_pull_requests(state="open")

                open_prs = _run_async(fetch_prs())
                results["prs_found"] += len(open_prs)

                # Get already-reviewed PRs for this source
                reviewed_prs = {
                    (r.pr_number, r.pr_head_sha): r
                    for r in db.query(GitPRReview).filter(
                        GitPRReview.source_id == source.id
                    ).all()
                }

                # Get the review agent
                review_agent = db.query(Agent).filter(
                    Agent.id == source.pr_review_agent_id
                ).first()

                if not review_agent:
                    logger.warning(f"Review agent not found for source: {source.slug}")
                    continue

                for pr in open_prs:
                    pr_key = (pr.number, pr.head_sha)

                    # Skip if already reviewed at this SHA
                    if pr_key in reviewed_prs:
                        existing = reviewed_prs[pr_key]
                        if existing.review_status in ("approved", "changes_requested", "commented"):
                            results["prs_skipped"] += 1
                            continue

                    # Check path filters if configured
                    if source.pr_review_paths:
                        pr_files = _run_async(_get_pr_files(github_token, owner, repo, pr.number))
                        matching_files = _filter_files_by_paths(pr_files, source.pr_review_paths)
                        if not matching_files:
                            logger.debug(f"PR #{pr.number} has no files matching path filters")
                            results["prs_skipped"] += 1
                            continue

                    # Create or update review record
                    review_record = reviewed_prs.get(pr_key)
                    if not review_record:
                        review_record = GitPRReview(
                            source_id=source.id,
                            pr_number=pr.number,
                            pr_title=pr.title,
                            pr_author=pr.user.login if pr.user else "unknown",
                            pr_head_sha=pr.head_sha,
                            review_status="pending",
                            reviewed_by_agent_id=review_agent.id,
                        )
                        db.add(review_record)
                        db.flush()

                    # Trigger agent review
                    try:
                        review_result = _trigger_agent_pr_review(
                            db=db,
                            agent=review_agent,
                            source=source,
                            pr=pr,
                            owner=owner,
                            repo=repo,
                            github_token=github_token,
                        )

                        review_record.review_status = review_result.get("status", "error")
                        review_record.review_body = review_result.get("body")
                        review_record.review_id = review_result.get("review_id")
                        review_record.review_comments = review_result.get("comments")

                        results["prs_reviewed"] += 1
                        results["details"].append({
                            "source": source.slug,
                            "pr_number": pr.number,
                            "status": review_result.get("status"),
                        })

                    except Exception as e:
                        logger.error(f"Failed to review PR #{pr.number}: {e}")
                        review_record.review_status = "error"
                        results["errors"].append({
                            "source": source.slug,
                            "pr_number": pr.number,
                            "error": str(e),
                        })

                db.commit()

            except Exception as e:
                logger.error(f"Failed to check PRs for source {source.slug}: {e}")
                results["errors"].append({
                    "source": source.slug,
                    "error": str(e),
                })

        if results["errors"]:
            results["status"] = "partial"

        logger.info(
            f"PR review check complete: {results['prs_found']} found, "
            f"{results['prs_reviewed']} reviewed, {results['prs_skipped']} skipped"
        )

        return results

    except Exception as e:
        logger.error(f"PR review task failed: {e}", exc_info=True)
        raise
    finally:
        db.close()


def _get_github_token_for_source(db, source) -> Optional[str]:
    """Get GitHub access token for the source's ecosystem."""
    from modules.services.unified_credential_service import UnifiedCredentialService

    try:
        cred_service = UnifiedCredentialService(db, ecosystem_id=source.ecosystem_id)
        cred = cred_service.get_credential("github", "access_token")
        return cred.get("value") if cred else None
    except Exception as e:
        logger.warning(f"Failed to get GitHub token: {e}")
        return None


async def _get_pr_files(github_token: str, owner: str, repo: str, pr_number: int) -> list:
    """Get list of files changed in a PR."""
    async with GitHub(github_token, owner=owner, repo=repo) as gh:
        return await gh.pull_requests.list_pr_files(pr_number)


def _filter_files_by_paths(pr_files: list, path_patterns: list) -> list:
    """Filter PR files by path patterns (glob-style)."""
    import fnmatch

    matching = []
    for f in pr_files:
        filename = f.filename if hasattr(f, 'filename') else str(f)
        for pattern in path_patterns:
            if fnmatch.fnmatch(filename, pattern):
                matching.append(filename)
                break
    return matching


def _trigger_agent_pr_review(
    db,
    agent,
    source,
    pr,
    owner: str,
    repo: str,
    github_token: str,
) -> dict:
    """
    Trigger the review agent to review a PR.

    Returns dict with:
        - status: "approved", "changes_requested", "commented", or "error"
        - body: review body text
        - review_id: GitHub review ID (if created)
        - comments: list of inline comments (if any)
    """
    from modules.providers.github import GitHub

    # Get PR diff for context
    async def get_pr_context():
        async with GitHub(github_token, owner=owner, repo=repo) as gh:
            files = await gh.pull_requests.list_pr_files(pr.number)
            # Get the PR description and files summary
            return {
                "title": pr.title,
                "body": pr.body or "",
                "author": pr.user.login if pr.user else "unknown",
                "files": [
                    {
                        "filename": f.filename,
                        "status": f.status,
                        "additions": f.additions,
                        "deletions": f.deletions,
                        "patch": f.patch[:2000] if f.patch else None,  # Truncate large patches
                    }
                    for f in files[:20]  # Limit to 20 files
                ],
                "url": pr.html_url,
            }

    pr_context = _run_async(get_pr_context())

    # Build the review prompt
    review_prompt = f"""Review the following pull request and provide feedback:

**PR #{pr.number}: {pr_context['title']}**
**Author:** {pr_context['author']}
**URL:** {pr_context['url']}

**Description:**
{pr_context['body'] or '(No description provided)'}

**Files Changed ({len(pr_context['files'])} files):**
"""

    for f in pr_context["files"]:
        review_prompt += f"\n- `{f['filename']}` ({f['status']}, +{f['additions']}/-{f['deletions']})"
        if f.get("patch"):
            review_prompt += f"\n```diff\n{f['patch']}\n```"

    review_prompt += """

Please review this PR and provide:
1. A summary of the changes
2. Any issues or concerns (bugs, security, performance, style)
3. Your recommendation: APPROVE, REQUEST_CHANGES, or COMMENT

Format your response as:
**Summary:** [your summary]
**Issues:** [list any issues or "None"]
**Recommendation:** [APPROVE|REQUEST_CHANGES|COMMENT]
**Review Comment:** [the comment to post on the PR]
"""

    # Invoke the agent
    from modules.services.agent_invocation_service import AgentInvocationService

    invocation_service = AgentInvocationService(db, ecosystem_id=source.ecosystem_id)

    response = _run_async(invocation_service.invoke_agent(
        agent_slug=agent.slug,
        prompt=review_prompt,
        context={"pr_number": pr.number, "repo": f"{owner}/{repo}"},
    ))

    # Parse the agent's response
    response_text = response.get("response", "") if isinstance(response, dict) else str(response)

    # Determine recommendation from response
    recommendation = "COMMENT"  # Default
    if "APPROVE" in response_text.upper() and "REQUEST_CHANGES" not in response_text.upper():
        recommendation = "APPROVE"
    elif "REQUEST_CHANGES" in response_text.upper():
        recommendation = "REQUEST_CHANGES"

    # Extract review comment
    review_body = response_text
    if "**Review Comment:**" in response_text:
        review_body = response_text.split("**Review Comment:**")[-1].strip()

    # Post the review to GitHub
    async def post_review():
        async with GitHub(github_token, owner=owner, repo=repo) as gh:
            # Map recommendation to GitHub event
            event_map = {
                "APPROVE": "APPROVE",
                "REQUEST_CHANGES": "REQUEST_CHANGES",
                "COMMENT": "COMMENT",
            }

            # Only auto-approve if source allows it
            event = event_map.get(recommendation, "COMMENT")
            if event == "APPROVE" and not source.pr_auto_approve:
                event = "COMMENT"
                review_body_with_note = f"{review_body}\n\n_Note: Auto-approval is disabled. This PR is recommended for approval._"
            else:
                review_body_with_note = review_body

            review = await gh.pull_requests.create_review(
                pr.number,
                body=review_body_with_note,
                event=event,
            )
            return review

    try:
        github_review = _run_async(post_review())
        return {
            "status": recommendation.lower().replace("_", "_"),
            "body": review_body,
            "review_id": github_review.id if hasattr(github_review, 'id') else None,
            "comments": [],
        }
    except Exception as e:
        logger.error(f"Failed to post review to GitHub: {e}")
        return {
            "status": "error",
            "body": review_body,
            "error": str(e),
        }


@celery_app.task(
    name="gitops.cleanup_old_logs",
    bind=True,
    max_retries=1,
)
def cleanup_old_sync_logs(self, days_to_keep: int = 30):
    """
    Clean up old git sync logs.

    Removes logs older than specified days to prevent database bloat.

    Args:
        days_to_keep: Number of days of logs to retain
    """
    from datetime import timedelta
    from modules.models import GitSyncLog

    db = SessionLocal()
    try:
        cutoff_date = datetime.now(timezone.utc) - timedelta(days=days_to_keep)

        deleted_count = db.query(GitSyncLog).filter(
            GitSyncLog.created_at < cutoff_date
        ).delete()

        db.commit()

        logger.info(f"Cleaned up {deleted_count} old git sync logs")

        return {
            "status": "success",
            "deleted_count": deleted_count,
        }

    except Exception as e:
        logger.error(f"Failed to cleanup git sync logs: {e}", exc_info=True)
        db.rollback()
        raise
    finally:
        db.close()
