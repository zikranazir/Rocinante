"""SQLAlchemy 2.0 ORM models for the review agent state store.

Schema mirrors PLAN.md §3.8 exactly. Type choices are portable between
Postgres 16 (production — via asyncpg) and SQLite (unit tests — aiosqlite),
so the same `metadata` object backs both the Alembic autogeneration and the
pytest fixtures.

Business logic does **not** live here. Repositories in `repositories.py`
own the queries and invariants; the models are dumb rows.
"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal

from sqlalchemy import (
    BigInteger,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

# SQLite only autoincrements on `INTEGER PRIMARY KEY` (rowid alias). The
# `.with_variant(Integer(), "sqlite")` fallback lets the same model serve
# Postgres (BIGINT) in production and SQLite in-memory for unit tests.
_BIG_PK = BigInteger().with_variant(Integer(), "sqlite")


class Base(DeclarativeBase):
    """Shared declarative base. All models hang off this.

    `metadata` is imported by Alembic's `env.py` (P0-5) for autogeneration.
    """


class Installation(Base):
    __tablename__ = "installations"

    # GitHub's installation id is the natural primary key — no surrogate.
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    account_login: Mapped[str] = mapped_column(String(255), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class PullRequest(Base):
    __tablename__ = "pull_requests"

    id: Mapped[int] = mapped_column(_BIG_PK, primary_key=True, autoincrement=True)
    repo_full_name: Mapped[str] = mapped_column(String(255), nullable=False)
    pr_number: Mapped[int] = mapped_column(nullable=False)
    head_sha: Mapped[str] = mapped_column(String(64), nullable=False)
    last_reviewed_sha: Mapped[str | None] = mapped_column(String(64), nullable=True)
    # One of: pending | reviewing | reviewed | error. Kept as free text rather
    # than an enum so state additions don't need a schema migration.
    status: Mapped[str | None] = mapped_column(String(32), nullable=True)

    threads: Mapped[list[ReviewThread]] = relationship(
        back_populates="pull_request",
        cascade="all, delete-orphan",
    )
    runs: Mapped[list[ReviewRun]] = relationship(
        back_populates="pull_request",
        cascade="all, delete-orphan",
    )
    mentions: Mapped[list[AgentMention]] = relationship(
        back_populates="pull_request",
        cascade="all, delete-orphan",
    )

    __table_args__ = (
        UniqueConstraint("repo_full_name", "pr_number", name="uq_pr_repo_number"),
        Index("ix_pr_repo_number", "repo_full_name", "pr_number"),
    )


class ReviewThread(Base):
    __tablename__ = "review_threads"

    id: Mapped[int] = mapped_column(_BIG_PK, primary_key=True, autoincrement=True)
    pr_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("pull_requests.id", ondelete="CASCADE"), nullable=False
    )
    path: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    anchor_line: Mapped[int | None] = mapped_column(nullable=True)
    anchor_sha: Mapped[str | None] = mapped_column(String(64), nullable=True)
    body_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    severity: Mapped[str | None] = mapped_column(String(32), nullable=True)
    gh_review_comment_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    pull_request: Mapped[PullRequest] = relationship(back_populates="threads")

    __table_args__ = (Index("ix_thread_pr", "pr_id"),)


class ReviewRun(Base):
    __tablename__ = "review_runs"

    id: Mapped[int] = mapped_column(_BIG_PK, primary_key=True, autoincrement=True)
    pr_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("pull_requests.id", ondelete="CASCADE"), nullable=False
    )
    head_sha: Mapped[str | None] = mapped_column(String(64), nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    tokens_in: Mapped[int | None] = mapped_column(nullable=True)
    tokens_out: Mapped[int | None] = mapped_column(nullable=True)
    # NUMERIC(10,4) keeps sub-cent cost precision without floating-point drift.
    cost_usd: Mapped[Decimal | None] = mapped_column(Numeric(10, 4), nullable=True)
    model: Mapped[str | None] = mapped_column(String(64), nullable=True)
    status: Mapped[str | None] = mapped_column(String(32), nullable=True)
    error: Mapped[str | None] = mapped_column(String, nullable=True)

    pull_request: Mapped[PullRequest] = relationship(back_populates="runs")

    __table_args__ = (Index("ix_run_pr", "pr_id"),)


class AgentMention(Base):
    __tablename__ = "agent_mentions"

    id: Mapped[int] = mapped_column(_BIG_PK, primary_key=True, autoincrement=True)
    pr_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("pull_requests.id", ondelete="CASCADE"), nullable=False
    )
    comment_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    # Intent is what Haiku classified the mention as (see P2-2).
    intent: Mapped[str | None] = mapped_column(String(64), nullable=True)
    model: Mapped[str | None] = mapped_column(String(64), nullable=True)
    cost_usd: Mapped[Decimal | None] = mapped_column(Numeric(10, 4), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    pull_request: Mapped[PullRequest] = relationship(back_populates="mentions")

    __table_args__ = (Index("ix_mention_pr", "pr_id"),)


__all__ = [
    "AgentMention",
    "Base",
    "Installation",
    "PullRequest",
    "ReviewRun",
    "ReviewThread",
]
