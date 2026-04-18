# review-agent

AI code review agent for GitHub PRs. LangGraph state machine + Claude (Haiku classifier / Sonnet review / Opus escalation), deployed as a hybrid GitHub App (webhook receiver on VPS) + GitHub Actions worker.

See:

- **[PLAN.md](PLAN.md)** — architectural design (components, model routing, security model).
- **[task.md](task.md)** — execution SSoT. Single source of truth for what to build next.
- **[CLAUDE.md](CLAUDE.md)** — guidance for Claude Code sessions working in this repo.

## Status

Phase 0 (setup) in progress. First usable review target: end of Phase 1 (~30h focused work).

## Stack

Python 3.12 · `uv` · FastAPI · LangGraph · `langchain-anthropic` · SQLAlchemy 2.0 async · asyncpg · Alembic · Postgres 16 · Docker Compose · Caddy · GitHub Actions.

## Local dev (once P0-4 is done)

```bash
uv sync
uv run ruff check .
uv run mypy packages services
uv run pytest
```

Full runbook will land in `docs/runbook.md` (task X-4).
