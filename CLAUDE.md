# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Repository status

Pre-implementation. This directory currently holds only planning artifacts — no code, no `pyproject.toml`, no tests yet. The first implementation task is **P0-4** (bootstrap the Python repo). Do not invent build/test commands; they will be introduced by P0-4 and P0-5.

## Document hierarchy

Three planning docs exist. Treat them with different weights:

- **PLAN.md** — architectural design (authoritative for *why* and *what*). Read §3 (components), §4 (model routing), §7 (prompt rules) before touching implementation.
- **task.md** — single source of truth for execution. Supersedes TASKS.md. Contains per-task `context/inputs/files/steps/acceptance/verify/guardrails` blocks and the Progress tracker table.

When in doubt: PLAN.md defines the system, task.md defines the next action.

## Task execution protocol

task.md encodes a strict workflow. Follow it exactly — do not freelance:

1. Pick one task where `status: todo` and **all** `depends_on` are `done`. Never skip dependencies.
2. Re-read the full task block before starting (context → inputs → files → steps → acceptance → verify → guardrails).
3. One task per session. Run the `verify:` command — must be green before flipping status.
4. On completion: set `status: done`, fill `completed_on: YYYY-MM-DD`, update the Progress tracker table at the top of task.md.
5. Commit format: `<type>(p<phase>): <task-id> <summary>` — e.g. `feat(p1): P1-8 implement minimal LangGraph review graph`. One commit per task.
6. If blocked: set `status: blocked`, write reason in `notes:`, move on.
7. Out-of-scope findings go in the "Discovered work" section at the end of task.md — do not silently expand task scope.

## Non-negotiable architectural constraints

These come from PLAN.md §3 and task.md guardrails. Violating them means a task is not done regardless of test output:

- **Read-only tools only.** The agent has `read_file`, `search_code`, `list_files`, `gh_pr_view`, `gh_issue_view`. There is no `write_file`, `edit_file`, or generic `run_shell`. Do not add write-capable tools.
- **Sandbox every subprocess.** All shell-based tools (ripgrep, find, gh CLI) must run via the `bwrap` wrapper in `services/review_agent/sandbox.py` with the flags in PLAN.md §3.6. Network allowlist: `api.github.com`, `api.anthropic.com`, `pypi.org`, `files.pythonhosted.org`, `registry.npmjs.org`.
- **Credential redactor is fail-closed.** If the redactor matches any token pattern in outbound content, the post is cancelled and an alert is logged. Never add a "skip redaction" bypass.
- **Webhook must ack in <1s.** `POST /webhook` verifies HMAC, returns 202, then dispatches via background task / `repository_dispatch`. No synchronous review work in the webhook handler.
- **Hard caps per review run:** 15 tool calls, 50k input tokens, 8k output tokens, 5 min walltime. Per-repo default: $10/day.

## Stack and conventions (from task.md "Conventions")

- Python 3.12. Package manager: **`uv`**. Lint/format: **`ruff`**. Types: **`mypy --strict`**.
- Async everywhere: `asyncio` + `httpx` (never `requests`). DB: SQLAlchemy 2.0 async + `asyncpg`.
- Tests: `pytest` + `pytest-asyncio`. Coverage target ≥60% in `packages/`, ≥40% overall.
- Logging: `structlog` JSON. Secrets: env vars only — never logged, never committed.
- Paths in task `files:` are relative to repo root (`review-agent/`) unless prefixed `/` (absolute VPS path).
- Pin new dependency versions; motivate additions in the PR description.

## Model routing (PLAN.md §4)

Hardcoded IDs used across the codebase:

| Role | Model ID |
|---|---|
| Classifier / simple Q&A | `claude-haiku-4-5-20251001` |
| Review draft + self-critique | `claude-sonnet-4-6` |
| Opus escalation (auth/**, migrations/**, crypto) | `claude-opus-4-6` |

Escalation is driven by path patterns in `.github/agent.yml` (Phase 5). Until that exists, Sonnet is default.

## Architectural topology (PLAN.md §2)

Hybrid split — keep the seam clean:

- **Webhook receiver** (FastAPI on VPS): thin brain. Verify HMAC, classify with Haiku, dispatch. Lives in `services/webhook/`.
- **Review worker** (GitHub Actions job): heavy lifting. LangGraph state machine, bwrap sandbox, posts results via gh API. Lives in `services/review_agent/`.
- **Postgres** (VPS): state store for PRs, threads, runs, mentions, cost ledger. Schemas in PLAN.md §3.8. Migrations via Alembic.

Webhook → Actions latency (30–60s) is acceptable; post a "Review starting…" comment so users know.

## Phase 1 MVP critical path

Blocking chain for first usable review: `P0-1 → P0-4 → P0-6 → P1-1 → P1-3 → P1-4 → P1-8 → P1-10 → P1-12` (~18h). Phase 1 DoD: open a PR in a test repo → review appears in <2 min with summary + inline comments + cost recorded.

Do not start Phase 4 (sandbox hardening) before Phase 3 is stable — hardening a moving target wastes work.

## Prompt signal/noise rules (PLAN.md §7)

When writing or iterating on `services/review_agent/prompts/*.md`, enforce:

1. Only flag what matters — skip style nits the linter already catches.
2. Every finding carries `confidence: 0..1`; drop <0.7 in `self_critique`.
3. Every claim must cite `file:line`; reject ungrounded assertions.
4. Cross-check PR scope against linked issue ("Closes #123").
5. Before flagging a pattern, grep for it — if >3 existing usages, it is convention, not a bug.
6. No "LGTM but…" spam. If nothing substantive, post summary only.
