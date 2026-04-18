"""Repository CRUD tests against an in-memory SQLite DB.

Using SQLite keeps these tests fast and dependency-free. Postgres-specific
behavior (server-side defaults, CASCADE ordering) is covered separately in
integration tests once the compose stack from P0-5/P0-6 lands.

The `session` fixture recreates the full schema per test to keep them
fully isolated — no shared state, no teardown footguns.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import UTC, datetime
from decimal import Decimal

import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import AsyncSession

from packages.state.models import Base
from packages.state.repositories import (
    AgentMentionRepo,
    InstallationRepo,
    PullRequestRepo,
    ReviewRunRepo,
    ReviewThreadRepo,
)
from packages.state.session import make_engine, make_sessionmaker


@pytest_asyncio.fixture
async def session() -> AsyncIterator[AsyncSession]:
    engine = make_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    sm = make_sessionmaker(engine)
    async with sm() as s:
        yield s
    await engine.dispose()


@pytest.mark.asyncio
async def test_installation_upsert_creates_then_updates(session: AsyncSession) -> None:
    repo = InstallationRepo(session)

    created = await repo.upsert(777, "octocat")
    assert created.id == 777
    assert created.account_login == "octocat"

    updated = await repo.upsert(777, "octocat-renamed")
    assert updated.id == 777
    assert updated.account_login == "octocat-renamed"


@pytest.mark.asyncio
async def test_pr_get_or_create_is_idempotent(session: AsyncSession) -> None:
    repo = PullRequestRepo(session)

    first = await repo.get_or_create("acme/widgets", 42, "c0ffee")
    second = await repo.get_or_create("acme/widgets", 42, "c0ffee")
    assert first.id == second.id
    assert second.status == "pending"


@pytest.mark.asyncio
async def test_pr_get_or_create_refreshes_head_sha_on_force_push(
    session: AsyncSession,
) -> None:
    repo = PullRequestRepo(session)

    pr_v1 = await repo.get_or_create("acme/widgets", 42, "sha-old")
    assert pr_v1.head_sha == "sha-old"

    pr_v2 = await repo.get_or_create("acme/widgets", 42, "sha-new")
    assert pr_v2.id == pr_v1.id
    assert pr_v2.head_sha == "sha-new"


@pytest.mark.asyncio
async def test_pr_unique_constraint_by_repo_and_number(session: AsyncSession) -> None:
    repo = PullRequestRepo(session)

    a = await repo.get_or_create("acme/widgets", 1, "x")
    b = await repo.get_or_create("acme/gadgets", 1, "y")
    assert a.id != b.id

    found = await repo.find_by_repo_pr("acme/widgets", 1)
    assert found is not None
    assert found.id == a.id


@pytest.mark.asyncio
async def test_pr_set_status_and_last_reviewed_sha(session: AsyncSession) -> None:
    repo = PullRequestRepo(session)
    pr = await repo.get_or_create("acme/widgets", 42, "sha-1")

    await repo.set_status(pr, "reviewing")
    await repo.set_last_reviewed_sha(pr, "sha-1")

    fresh = await repo.find_by_repo_pr("acme/widgets", 42)
    assert fresh is not None
    assert fresh.status == "reviewing"
    assert fresh.last_reviewed_sha == "sha-1"


@pytest.mark.asyncio
async def test_review_thread_crud_and_resolution(session: AsyncSession) -> None:
    pr = await PullRequestRepo(session).get_or_create("acme/widgets", 42, "sha-1")
    threads = ReviewThreadRepo(session)

    t = await threads.add(
        pr_id=pr.id,
        path="src/api.py",
        anchor_line=14,
        anchor_sha="sha-1",
        body_hash="hash-a",
        severity="medium",
    )

    open_before = await threads.find_unresolved_by_pr(pr.id)
    assert [x.id for x in open_before] == [t.id]

    when = datetime(2026, 4, 18, tzinfo=UTC)
    await threads.resolve(t, when)

    open_after = await threads.find_unresolved_by_pr(pr.id)
    assert open_after == []

    all_threads = await threads.find_by_pr(pr.id)
    assert len(all_threads) == 1
    assert all_threads[0].resolved_at is not None


@pytest.mark.asyncio
async def test_review_run_lifecycle_records_cost(session: AsyncSession) -> None:
    pr = await PullRequestRepo(session).get_or_create("acme/widgets", 42, "sha-1")
    runs = ReviewRunRepo(session)

    start = datetime(2026, 4, 18, 10, 0, tzinfo=UTC)
    run = await runs.start(
        pr_id=pr.id, head_sha="sha-1", model="claude-sonnet-4-6", when=start
    )
    assert run.status == "running"

    end = datetime(2026, 4, 18, 10, 1, tzinfo=UTC)
    await runs.finish(
        run,
        when=end,
        status="ok",
        tokens_in=1234,
        tokens_out=567,
        cost_usd=Decimal("0.0123"),
    )

    history = await runs.find_by_pr(pr.id)
    assert len(history) == 1
    row = history[0]
    assert row.status == "ok"
    assert row.tokens_in == 1234
    assert row.cost_usd == Decimal("0.0123")


@pytest.mark.asyncio
async def test_agent_mention_records_query_by_pr(session: AsyncSession) -> None:
    pr = await PullRequestRepo(session).get_or_create("acme/widgets", 42, "sha-1")
    mentions = AgentMentionRepo(session)

    await mentions.record(
        pr_id=pr.id,
        comment_id=9123456789,
        intent="qa_simple",
        model="claude-haiku-4-5-20251001",
        cost_usd=Decimal("0.0001"),
    )
    await mentions.record(
        pr_id=pr.id,
        comment_id=9123456790,
        intent="review_on_demand",
        model="claude-sonnet-4-6",
    )

    history = await mentions.find_by_pr(pr.id)
    assert len(history) == 2
    assert [m.intent for m in history] == ["qa_simple", "review_on_demand"]


@pytest.mark.asyncio
async def test_metadata_contains_five_tables() -> None:
    # Sanity: the schema defined in models.py has exactly the five tables
    # from PLAN.md §3.8. A future migration that drifts from this count
    # should trip this assertion and force a conscious update.
    tables = set(Base.metadata.tables.keys())
    assert tables == {
        "installations",
        "pull_requests",
        "review_threads",
        "review_runs",
        "agent_mentions",
    }
