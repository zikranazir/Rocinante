# ROCINANTE - CODE REVIEW AGENT

AI code review agent for GitHub PRs. LangGraph state machine + Claude (Haiku classifier / Sonnet review / Opus escalation), deployed as a hybrid GitHub App (webhook receiver on VPS) + GitHub Actions worker.


## Status

Phase 0 (setup) in progress · 6 / 60 tasks done · ~119h total estimate. First usable review: end of Phase 1.

- [ ] **Phase 0 · Setup** — 3 / 8 tasks · 9 pts
- [ ] **Phase 1 · MVP Review** — 3 / 14 tasks · 29 pts
- [ ] **Phase 2 · Conversational** — 0 / 7 tasks · 12 pts
- [ ] **Phase 3 · Incremental + Resolve** — 0 / 8 tasks · 18 pts
- [ ] **Phase 4 · Hardening** — 0 / 10 tasks · 18 pts
- [ ] **Phase 5 · Polish** — 0 / 7 tasks · 20 pts
- [ ] **Cross-cutting (X)** — 0 / 6 tasks · 13 pts

1 story point = 1 hour of focused work. Per-task status lives in [`docs/TASKS.md`](docs/TASKS.md).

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
