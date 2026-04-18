"""Repository layer for the state store.

One class per aggregate. Each method takes an `AsyncSession` explicitly —
tests instantiate a repo once and hand in the session; production code
resolves a session from the FastAPI dep. No globals, no singletons.

The repos flush but do not commit — commit/rollback is the caller's job
(FastAPI's per-request session boundary, or the test's fixture).
"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from .models import AgentMention, Installation, PullRequest, ReviewRun, ReviewThread


class InstallationRepo:
    def __init__(self, session: AsyncSession) -> None:
        self._s = session

    async def get(self, installation_id: int) -> Installation | None:
        return await self._s.get(Installation, installation_id)

    async def upsert(self, installation_id: int, account_login: str) -> Installation:
        existing = await self.get(installation_id)
        if existing is not None:
            existing.account_login = account_login
            await self._s.flush()
            return existing
        inst = Installation(id=installation_id, account_login=account_login)
        self._s.add(inst)
        await self._s.flush()
        return inst


class PullRequestRepo:
    def __init__(self, session: AsyncSession) -> None:
        self._s = session

    async def get_or_create(
        self, repo_full_name: str, pr_number: int, head_sha: str
    ) -> PullRequest:
        stmt = select(PullRequest).where(
            PullRequest.repo_full_name == repo_full_name,
            PullRequest.pr_number == pr_number,
        )
        result = await self._s.execute(stmt)
        pr = result.scalar_one_or_none()
        if pr is not None:
            # Refresh head_sha so re-opens and force-pushes don't stale-lock.
            pr.head_sha = head_sha
            await self._s.flush()
            return pr
        pr = PullRequest(
            repo_full_name=repo_full_name,
            pr_number=pr_number,
            head_sha=head_sha,
            status="pending",
        )
        self._s.add(pr)
        await self._s.flush()
        return pr

    async def find_by_repo_pr(
        self, repo_full_name: str, pr_number: int
    ) -> PullRequest | None:
        stmt = select(PullRequest).where(
            PullRequest.repo_full_name == repo_full_name,
            PullRequest.pr_number == pr_number,
        )
        return (await self._s.execute(stmt)).scalar_one_or_none()

    async def set_status(self, pr: PullRequest, status: str) -> None:
        pr.status = status
        await self._s.flush()

    async def set_last_reviewed_sha(self, pr: PullRequest, sha: str) -> None:
        pr.last_reviewed_sha = sha
        await self._s.flush()


class ReviewThreadRepo:
    def __init__(self, session: AsyncSession) -> None:
        self._s = session

    async def add(
        self,
        *,
        pr_id: int,
        path: str | None,
        anchor_line: int | None,
        anchor_sha: str | None,
        body_hash: str | None,
        severity: str | None,
        gh_review_comment_id: int | None = None,
    ) -> ReviewThread:
        thread = ReviewThread(
            pr_id=pr_id,
            path=path,
            anchor_line=anchor_line,
            anchor_sha=anchor_sha,
            body_hash=body_hash,
            severity=severity,
            gh_review_comment_id=gh_review_comment_id,
        )
        self._s.add(thread)
        await self._s.flush()
        return thread

    async def find_by_pr(self, pr_id: int) -> list[ReviewThread]:
        stmt = select(ReviewThread).where(ReviewThread.pr_id == pr_id)
        return list((await self._s.execute(stmt)).scalars().all())

    async def find_unresolved_by_pr(self, pr_id: int) -> list[ReviewThread]:
        stmt = select(ReviewThread).where(
            ReviewThread.pr_id == pr_id,
            ReviewThread.resolved_at.is_(None),
        )
        return list((await self._s.execute(stmt)).scalars().all())

    async def resolve(self, thread: ReviewThread, when: datetime) -> None:
        thread.resolved_at = when
        await self._s.flush()


class ReviewRunRepo:
    def __init__(self, session: AsyncSession) -> None:
        self._s = session

    async def start(
        self, *, pr_id: int, head_sha: str, model: str, when: datetime
    ) -> ReviewRun:
        run = ReviewRun(
            pr_id=pr_id,
            head_sha=head_sha,
            model=model,
            status="running",
            started_at=when,
        )
        self._s.add(run)
        await self._s.flush()
        return run

    async def finish(
        self,
        run: ReviewRun,
        *,
        when: datetime,
        status: str,
        tokens_in: int | None = None,
        tokens_out: int | None = None,
        cost_usd: Decimal | None = None,
        error: str | None = None,
    ) -> None:
        run.finished_at = when
        run.status = status
        run.tokens_in = tokens_in
        run.tokens_out = tokens_out
        run.cost_usd = cost_usd
        run.error = error
        await self._s.flush()

    async def find_by_pr(self, pr_id: int) -> list[ReviewRun]:
        stmt = select(ReviewRun).where(ReviewRun.pr_id == pr_id).order_by(ReviewRun.id)
        return list((await self._s.execute(stmt)).scalars().all())


class AgentMentionRepo:
    def __init__(self, session: AsyncSession) -> None:
        self._s = session

    async def record(
        self,
        *,
        pr_id: int,
        comment_id: int | None,
        intent: str | None,
        model: str | None,
        cost_usd: Decimal | None = None,
    ) -> AgentMention:
        mention = AgentMention(
            pr_id=pr_id,
            comment_id=comment_id,
            intent=intent,
            model=model,
            cost_usd=cost_usd,
        )
        self._s.add(mention)
        await self._s.flush()
        return mention

    async def find_by_pr(self, pr_id: int) -> list[AgentMention]:
        stmt = select(AgentMention).where(AgentMention.pr_id == pr_id).order_by(AgentMention.id)
        return list((await self._s.execute(stmt)).scalars().all())


__all__ = [
    "AgentMentionRepo",
    "InstallationRepo",
    "PullRequestRepo",
    "ReviewRunRepo",
    "ReviewThreadRepo",
]
