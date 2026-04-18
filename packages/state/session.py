"""Async SQLAlchemy engine / session factory.

`make_engine` and `make_sessionmaker` are the plumbing — call them once per
process. `session_dependency(sessionmaker)` is the FastAPI dep: yields an
`AsyncSession`, commits on success, rolls back on exception, always closes.

We never expose the engine globally — callers thread it through explicit
parameters to keep tests cheap and the shutdown path sane.
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Callable

from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)


def make_engine(database_url: str, *, echo: bool = False) -> AsyncEngine:
    """Build an async engine. `database_url` must be an `...+asyncpg://` DSN in
    production; tests pass `sqlite+aiosqlite:///:memory:`.
    """
    # `future=True` is the 2.0 default and redundant, but we keep it explicit
    # so the intent survives any future SQLAlchemy renames.
    return create_async_engine(database_url, echo=echo, future=True)


def make_sessionmaker(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    """Build the session factory. `expire_on_commit=False` is important for
    async: accessing an expired attribute would trigger a lazy reload that
    can't run outside a session context.
    """
    return async_sessionmaker(engine, expire_on_commit=False, autoflush=False)


def session_dependency(
    sessionmaker: async_sessionmaker[AsyncSession],
) -> Callable[[], AsyncIterator[AsyncSession]]:
    """FastAPI dep factory. Use as `Depends(session_dependency(app.state.sm))`."""

    async def _dep() -> AsyncIterator[AsyncSession]:
        async with sessionmaker() as session:
            try:
                yield session
                await session.commit()
            except Exception:
                await session.rollback()
                raise

    return _dep


__all__ = ["make_engine", "make_sessionmaker", "session_dependency"]
