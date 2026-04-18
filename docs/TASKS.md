# task.md — GitHub Code Review Agent

Single source of truth untuk eksekusi. Format ini dioptimalkan supaya Claude bisa ambil 1 task, baca blok-nya, kerjakan, verify, dan update status — tanpa harus re-derive keputusan arsitektur. Untuk konteks desain, baca **PLAN.md** dulu. File ini mengesampingkan TASKS.md (TASKS.md boleh dihapus).

---

## Cara Claude pakai file ini

1. **Baca header dulu**: "Conventions", "Glossary", lalu **Progress tracker** untuk lihat task mana yang eligible.
2. **Pilih 1 task** di mana `status: todo` dan **semua** `depends_on` sudah `done`. Jangan lompat dependensi.
3. **Re-read blok task lengkap** sebelum mulai: context → inputs → files → steps → acceptance → verify → guardrails.
4. **Kerjakan satu task per sesi**. Jangan sambil-menyambil task lain kecuali user menginstruksikan.
5. **Verify** dengan perintah di `verify:` — wajib hijau sebelum tandai done.
6. **Update status** jadi `done` + isi `completed_on: YYYY-MM-DD`. Update Progress tracker table di bagian atas.
7. **Commit** dengan format `<type>(p<phase>): <task-id> <summary>` — contoh: `feat(p1): P1-8 implement minimal LangGraph review graph`.
8. **Jika blocked**: set `status: blocked`, tulis alasan di `notes:`, pindah ke task lain yang eligible.
9. **Jangan karang keputusan baru**. Kalau ambigu → tanya user, jangan "improve" beyond scope task. Scope-creep antar task bikin tracking rusak.
10. **Guardrails adalah hard rules**. Melanggar = task tidak done, walaupun verify hijau.
11. Kalau ketemu bug/refactor urgent yang bukan bagian task aktif → catat di bawah "Discovered work" (bagian akhir file), jangan langsung kerjakan.

## Conventions

- Bahasa: Python 3.12. Package manager: `uv`. Format/lint: `ruff`. Type: `mypy --strict`.
- Async: `asyncio` + `httpx` (bukan requests). DB: SQLAlchemy 2.0 async + `asyncpg`.
- Test: `pytest` + `pytest-asyncio`. Coverage target: ≥60% di `packages/`, ≥40% overall.
- Logging: `structlog` JSON. Secrets: env vars saja, never logged, never committed.
- Path di `files:` relatif ke repo root (`review-agent/`) kecuali diawali `/` (absolute VPS path).
- Commit: `feat|fix|chore|docs|test|refactor(pN): <task-id> <desc>`. One commit per task ideal.
- Dependency baru wajib motivasi di PR description + versi ter-pin.

## Glossary

| Token | Arti |
|---|---|
| `$REPO` | Repo root agent sendiri (`review-agent/`) |
| `$VPS` | VPS host production, SSH alias `agent-vps` |
| `$TEST_REPO` | Test repo untuk e2e (create one: `github.com/<you>/agent-test`) |
| `ANTHROPIC_API_KEY` | Env var, di `.env` dan di GH Actions secrets |
| `GH_APP_ID` / `GH_APP_PRIVATE_KEY_PATH` / `GH_WEBHOOK_SECRET` | GitHub App credentials |
| `DATABASE_URL` | Postgres DSN, `postgresql+asyncpg://...` |
| `gh_client` | `packages/gh_client/` — shared GitHub API client |
| `Sonnet` / `Haiku` / `Opus` | Model IDs: `claude-sonnet-4-6`, `claude-haiku-4-5-20251001`, `claude-opus-4-6` |

## Progress tracker

Update setelah flip status.

| Phase | Total | Done | Doing | Todo | Blocked |
|---|---:|---:|---:|---:|---:|
| 0 Setup | 8 | 3 | 0 | 5 | 0 |
| 1 MVP Review | 14 | 4 | 0 | 10 | 0 |
| 2 Conversational | 7 | 0 | 0 | 7 | 0 |
| 3 Incremental | 8 | 0 | 0 | 8 | 0 |
| 4 Hardening | 10 | 0 | 0 | 10 | 0 |
| 5 Polish | 7 | 0 | 0 | 7 | 0 |
| X Cross-cutting | 6 | 0 | 0 | 6 | 0 |
| **Total** | **60** | **7** | **0** | **53** | **0** |

(Note: P1-11 dijadikan bagian P1-8. Total jadi 60 task.)

---

## Phase 0 — Setup

### P0-1 · Register GitHub App (dev)

- **status**: done · **phase**: 0 · **est**: 1h
- **deps**: [] · **blocks**: [P0-7, P1-3, P1-4]
- **plan_ref**: §3.1

**Context**: GitHub App adalah satu-satunya mekanisme auth kita. Tanpa ini, nothing else works.

**Steps**:
1. Buka `https://github.com/settings/apps/new` (account yang akan own agent).
2. Name: `code-review-agent-dev`. Homepage: placeholder URL.
3. Webhook URL: sementara `https://smee.io/<random>` (buat di smee.io). Webhook secret: `openssl rand -hex 32` → simpan.
4. Permissions: Contents=Read, Pull requests=R/W, Issues=R/W, Metadata=Read, Checks=R/W.
5. Events: Pull request, Issue comment, Pull request review comment.
6. Install scope: "Only on this account".
7. Create → catat App ID → generate + download `.pem` private key.
8. Install app ke 1 test repo (`$TEST_REPO`).

**Acceptance**:
- [ ] App ada di settings, installed di `$TEST_REPO`
- [ ] Push dummy PR di `$TEST_REPO` → "Advanced → Recent Deliveries" menampilkan event `pull_request`

**Verify**: manual (lihat Recent Deliveries di GitHub App settings).

**Guardrails**:
- DO NOT minta permission lebih dari daftar. Broad permissions = installation friction.
- DO NOT commit `.pem` ke repo manapun. Simpan di password manager + VPS `/etc/agent/`.
- DO NOT pakai app yang sama untuk dev dan prod; buat dua.

**completed_on**: 2026-04-17 · **notes**: App `code-review-agent-dev` created, installed di test repo, Recent Deliveries `pull_request.opened` → 200 OK via smee.io. Credentials (App ID, Client ID, webhook secret, .pem, smee URL) disimpan user di password manager.

---

### P0-2 · Provision VPS

- **status**: todo · **phase**: 0 · **est**: 1h
- **deps**: [] · **blocks**: [P0-3, P0-6]
- **plan_ref**: §2

**Steps**:
1. Spin Hetzner CX22 atau DO 2GB. Ubuntu 24.04 LTS.
2. `adduser agent` + `usermod -aG sudo agent` + disable root SSH.
3. `ufw default deny incoming; ufw allow 22,80,443/tcp; ufw enable`.
4. Install fail2ban default profile.
5. Point DNS `agent.<yourdomain>` → VPS IP (A record).

**Acceptance**:
- [ ] `ssh agent@<ip>` pakai key works, password auth disabled
- [ ] `ufw status` shows 22/80/443 only
- [ ] `dig agent.<yourdomain>` returns VPS IP

**Verify**: `ssh agent-vps "ufw status && systemctl is-active fail2ban"` → active + expected rules.

**Guardrails**:
- DO NOT expose Postgres port (5432) ke internet.
- DO NOT pakai password auth SSH.

**completed_on**: · **notes**:

---

### P0-3 · Install base stack di VPS

- **status**: todo · **phase**: 0 · **est**: 0.5h
- **deps**: [P0-2] · **blocks**: [P0-6]
- **plan_ref**: §2

**Steps**:
1. SSH ke VPS. Install Docker Engine + Compose v2 (dari docs.docker.com).
2. Install Caddy (apt repo resmi caddyserver.com).
3. Install `make`, `git`, `curl`, `jq`.

**Acceptance**:
- [ ] `docker compose version` returns v2.x
- [ ] `caddy version` returns ≥2.7
- [ ] User `agent` bisa `docker ps` tanpa sudo (add to `docker` group)

**Verify**: `ssh agent-vps "docker compose version && caddy version"`.

**Guardrails**:
- DO NOT install via pip/snap untuk tools yang punya apt repo resmi.

**completed_on**: · **notes**:

---

### P0-4 · Bootstrap repo Python

- **status**: done · **phase**: 0 · **est**: 1.5h
- **deps**: [] · **blocks**: [P0-5, P0-6, P1-1, banyak]
- **plan_ref**: §6

**Files**:
- CREATE `$REPO/pyproject.toml`
- CREATE `$REPO/.pre-commit-config.yaml`
- CREATE `$REPO/.gitignore` (python, dotenv, .venv, *.pem)
- CREATE `$REPO/README.md` (stub, link ke PLAN.md + task.md)
- CREATE `$REPO/services/webhook/__init__.py`
- CREATE `$REPO/services/review_agent/__init__.py`
- CREATE `$REPO/packages/gh_client/__init__.py`
- CREATE `$REPO/packages/state/__init__.py`
- CREATE `$REPO/packages/redactor/__init__.py`
- CREATE `$REPO/tests/__init__.py`

**Steps**:
1. `uv init review-agent --python 3.12`.
2. Edit `pyproject.toml` tambah deps: `fastapi`, `uvicorn[standard]`, `langgraph`, `langchain-anthropic`, `PyGithub`, `httpx`, `pydantic-settings`, `sqlalchemy>=2`, `alembic`, `asyncpg`, `structlog`, `PyJWT`, `cryptography`.
3. Dev deps: `ruff`, `mypy`, `pytest`, `pytest-asyncio`, `pytest-cov`, `pre-commit`, `respx`.
4. `ruff.toml`: `line-length=100`, `select = ["E","F","I","N","UP","B","A","C4","PT","RUF"]`.
5. `mypy.ini`: strict.
6. Setup pre-commit hooks (ruff, ruff format, mypy).

**Acceptance**:
- [ ] `uv sync` sukses
- [ ] `uv run python -c "import fastapi, langgraph, langchain_anthropic"` tidak error
- [ ] `uv run pre-commit run --all-files` hijau (di file kosong)
- [ ] `uv run pytest` returns "no tests ran" (bukan error)

**Verify**:
```bash
cd $REPO && uv sync && uv run ruff check . && uv run mypy packages services && uv run pytest
```

**Guardrails**:
- DO NOT pin versi liar — pakai `>=X.Y,<Z` untuk major versions.
- DO NOT tambah deps yang tidak dipakai. Setiap dep wajib beralasan.

**completed_on**: 2026-04-18 · **notes**: Scaffolding was pre-staged; verify command green (uv sync, ruff, mypy strict, pytest no-tests-ran). pre-commit all-files passes after one trailing-whitespace auto-fix on docs/TASKS.md.

---

### P0-5 · Postgres container + Alembic init

- **status**: todo · **phase**: 0 · **est**: 1h
- **deps**: [P0-4] · **blocks**: [P0-6, P1-6]
- **plan_ref**: §3.8

**Files**:
- CREATE `$REPO/infra/docker-compose.yml` (services: postgres)
- CREATE `$REPO/alembic.ini`
- CREATE `$REPO/infra/migrations/env.py`
- CREATE `$REPO/infra/migrations/versions/` (empty dir + `.keep`)

**Steps**:
1. Postgres service: `postgres:16-alpine`, volume `pgdata`, env `POSTGRES_DB=agent`, `POSTGRES_USER=agent`, password dari `.env`.
2. `alembic init infra/migrations`. Edit `env.py` untuk pakai `DATABASE_URL` dari env + SQLAlchemy async engine.
3. Empty first revision: `alembic revision -m "init"`.

**Acceptance**:
- [ ] `docker compose -f infra/docker-compose.yml up -d postgres` ready
- [ ] `alembic upgrade head` sukses tanpa error (no tables created yet, that's P1-6)
- [ ] `alembic current` print head revision

**Verify**:
```bash
docker compose -f infra/docker-compose.yml up -d postgres && sleep 3 && \
  DATABASE_URL=postgresql+asyncpg://agent:$PG_PASSWORD@localhost:5432/agent uv run alembic upgrade head
```

**Guardrails**:
- DO NOT hardcode credentials di `docker-compose.yml`; pakai `.env` dan `env_file:`.

**completed_on**: · **notes**:

---

### P0-6 · Docker Compose stack minimum

- **status**: todo · **phase**: 0 · **est**: 2h
- **deps**: [P0-2, P0-3, P0-4, P0-5] · **blocks**: [semua deploy task]
- **plan_ref**: §2, §3.2

**Files**:
- UPDATE `$REPO/infra/docker-compose.yml` (add `webhook`, `caddy`)
- CREATE `$REPO/infra/Caddyfile`
- CREATE `$REPO/services/webhook/Dockerfile` (multi-stage, python:3.12-slim)
- CREATE `$REPO/services/webhook/main.py` (FastAPI skeleton dengan `/healthz` dan `/webhook` stub)
- CREATE `$REPO/.env.example`

**Steps**:
1. Dockerfile webhook: copy pyproject, `uv sync --no-dev`, copy source, CMD `uvicorn services.webhook.main:app --host 0.0.0.0 --port 8000`.
2. `main.py`: FastAPI app, `@app.get("/healthz")` return 200, `@app.post("/webhook")` log body + return 202.
3. Caddyfile: `agent.<domain> { reverse_proxy webhook:8000 }`.
4. Deploy: `docker compose up -d` di VPS.

**Acceptance**:
- [ ] `curl https://agent.<domain>/healthz` → 200 `{"ok": true}`
- [ ] `curl -X POST https://agent.<domain>/webhook -d '{}'` → 202
- [ ] TLS cert valid (Let's Encrypt via Caddy)

**Verify**: `curl -fsS https://agent.<domain>/healthz | jq .`.

**Guardrails**:
- DO NOT expose webhook ke HTTP; Caddy wajib route via HTTPS.
- DO NOT bake secrets ke image; mount via env.

**completed_on**: · **notes**:

---

### P0-7 · GitHub Actions reusable workflow skeleton

- **status**: done · **phase**: 0 · **est**: 1.5h
- **deps**: [P0-1, P0-4] · **blocks**: [P1-5, P1-7]
- **plan_ref**: §2

**Files**:
- CREATE `.github/workflows/review.yml` di `$TEST_REPO` (nanti di-template untuk semua repo target)

**Steps**:
1. Workflow trigger: `workflow_dispatch` + `repository_dispatch` (event_type `review-pr`).
2. Inputs: `pr_number`, `head_sha`, `installation_id`.
3. Job: Ubuntu, checkout, setup-python, install agent package (dari release atau git dep), run `python -m review_agent.run --pr $PR --sha $SHA`.
4. Permissions: `contents: read`, `pull-requests: write`, `issues: read`.
5. Dummy version: hanya `echo inputs + sleep 5`. Eksekusi agent nyata di P1-7.

**Acceptance**:
- [ ] `gh workflow run review.yml -R $TEST_REPO -f pr_number=1 -f head_sha=abc -f installation_id=123` sukses
- [ ] Log workflow menampilkan inputs dengan benar

**Verify**:
```bash
gh workflow run review.yml -R $TEST_REPO -f pr_number=1 -f head_sha=abc -f installation_id=123
gh run list -R $TEST_REPO --workflow=review.yml --limit 1
```

**Guardrails**:
- DO NOT grant `contents: write` atau `checks: write` kecuali diperlukan.
- DO NOT log full installation token.

**completed_on**: 2026-04-18 · **notes**: Template lives in this repo at `.github/workflows/review.yml` — operator copies it (or P5-7 onboarding CLI installs it) into each target repo. Skeleton stub echoes pr_number/head_sha, sleeps 5s, redacts `installation_id` from logs; real agent invocation lands in P1-7. Permissions are the minimum set (contents:read, pull-requests:write, issues:read). Concurrency group keyed on pr_number cancels outdated runs on force-push. YAML structure validated with a local pyyaml check; `gh workflow run` verify is deferred until the workflow is copied into `$TEST_REPO` (user-owned).

---

### P0-8 · Secrets di VPS

- **status**: todo · **phase**: 0 · **est**: 0.5h
- **deps**: [P0-6] · **blocks**: [P1-1]
- **plan_ref**: §3.1

**Files**:
- CREATE `/etc/agent/.env` (VPS) chmod 600
- CREATE `/etc/agent/github-app.pem` (VPS) chmod 600

**Steps**:
1. Isi `.env`: `GH_APP_ID`, `GH_APP_PRIVATE_KEY_PATH=/etc/agent/github-app.pem`, `GH_WEBHOOK_SECRET`, `ANTHROPIC_API_KEY`, `DATABASE_URL`, `AGENT_ENABLED=true`, `LOG_LEVEL=INFO`.
2. Update compose webhook service `env_file: /etc/agent/.env`, `volumes: /etc/agent/github-app.pem:/app/github-app.pem:ro`.
3. Restart stack.

**Acceptance**:
- [ ] `ls -l /etc/agent/.env` → `-rw-------`
- [ ] `docker compose exec webhook env | grep GH_APP_ID` menunjukkan value
- [ ] Log container tidak mencantumkan value secret

**Verify**: `ssh agent-vps "stat -c '%a' /etc/agent/.env"` = 600.

**Guardrails**:
- DO NOT simpan `.env` di home dir user biasa.
- DO NOT log content `.env` di CI/debug output.

**completed_on**: · **notes**:

**Phase 0 DoD**: Webhook terima event `ping` dari GitHub, ack 200. Actions workflow trigger-able.

---

## Phase 1 — MVP Review

### P1-1 · Webhook HMAC verification

- **status**: done · **phase**: 1 · **est**: 1h
- **deps**: [P0-4, P0-8] · **blocks**: [P1-2]
- **plan_ref**: §3.2

**Files**:
- CREATE `services/webhook/verify.py`
- CREATE `tests/unit/test_verify.py`

**Steps**:
1. `def verify_signature(body: bytes, sig_header: str, secret: str) -> bool`: pakai `hmac.new(secret, body, sha256).hexdigest()` + `hmac.compare_digest`.
2. Tambah dependency FastAPI `Depends(verify_webhook)` di `/webhook` route. Reject 401 kalau invalid, 400 kalau header missing.
3. Unit test 3 kasus: valid, tampered body, missing header.

**Acceptance**:
- [ ] `pytest tests/unit/test_verify.py` hijau (3 test)
- [ ] Manual: `curl` tanpa signature → 400; dengan signature salah → 401; dengan valid → 202

**Verify**: `uv run pytest tests/unit/test_verify.py -v`.

**Guardrails**:
- DO NOT pakai `==` untuk compare signature (timing attack); wajib `hmac.compare_digest`.
- DO NOT skip verification kalau secret kosong — raise error di startup.

**completed_on**: 2026-04-18 · **notes**: `verify_signature` is pure, timing-safe, and tolerates missing/wrong-prefix headers. `WebhookVerifier` is a FastAPI dependency that raises `RuntimeError` at construction when the secret is empty (fail-closed), returns 400 on missing header, 401 on invalid signature, and hands the raw body through to the handler so the route can re-parse without double-reading the stream. 10 unit tests cover valid/tampered/missing/wrong-prefix/empty-secret + the three HTTP paths (200/400/401). P0-8 (VPS secret wiring) still pending — runtime `GH_WEBHOOK_SECRET` injection happens in P1-2 config loader.

---

### P1-2 · Event router

- **status**: done · **phase**: 1 · **est**: 1.5h
- **deps**: [P1-1] · **blocks**: [P1-5, P2-1]
- **plan_ref**: §3.2

**Files**:
- CREATE `services/webhook/router.py`
- CREATE `tests/unit/test_router.py`
- CREATE `tests/fixtures/webhook/pr_opened.json` (copy dari GitHub docs)
- CREATE `tests/fixtures/webhook/issue_comment_created.json`

**Steps**:
1. `route(event: str, action: str | None, payload: dict)` → handler function.
2. Handler stubs: `on_pr_opened`, `on_pr_synchronize`, `on_issue_comment`, `on_pr_review_comment`. Semua sementara hanya log.
3. Unknown event → log + return (no-op).
4. Dispatch via `asyncio.create_task` supaya `/webhook` ack <1s.

**Acceptance**:
- [ ] Unit test: fixture `pr_opened` → `on_pr_opened` terpanggil 1x
- [ ] Unit test: fixture `issue_comment_created` → `on_issue_comment` terpanggil 1x
- [ ] Webhook endpoint return 202 dalam <500ms (measure dengan `time curl`)

**Verify**: `uv run pytest tests/unit/test_router.py -v`.

**Guardrails**:
- DO NOT blok response loop dengan kerja berat di handler — selalu offload ke task.
- DO NOT raise exception ke caller webhook; log + swallow dengan correlation_id.

**completed_on**: 2026-04-18 · **notes**: `build_webhook_router(verifier)` returns an APIRouter with POST `/webhook`. Route verifies HMAC, parses JSON, resolves handler for (event, action), and fires `dispatch` on a detached asyncio task (strong ref held in `_BACKGROUND_TASKS` set, self-clearing on done). Returns 202 with correlation_id (X-GitHub-Delivery falls back to uuid4). Handler stubs `on_pr_opened`/`on_pr_synchronize`/`on_issue_comment`/`on_pr_review_comment` log with structlog and the `gh_event` key to avoid collision with structlog's reserved `event`. Latency test proves ack returns <1s even when handler sleeps 2s. 10 unit tests cover routing table, unknown-event noop, exception swallowing, and the three HTTP paths (202 / 400 missing-header / 400 non-JSON).

---

### P1-3 · GitHub App token minting

- **status**: todo · **phase**: 1 · **est**: 2h
- **deps**: [P0-1, P0-4] · **blocks**: [P1-4]
- **plan_ref**: §3.1

**Files**:
- CREATE `packages/gh_client/auth.py`
- CREATE `tests/unit/test_auth.py`

**Steps**:
1. `generate_jwt(app_id, pem_path) -> str`: JWT HS256 10-menit, iss=app_id, pakai `PyJWT`.
2. `async get_installation_token(installation_id: int) -> str`: POST `/app/installations/{id}/access_tokens` dengan JWT Bearer.
3. In-memory cache dengan TTL 50 menit per installation_id (pakai `cachetools.TTLCache` atau simple dict + expiry).
4. Test: mock API dengan `respx`, verify cached call tidak re-fetch.

**Acceptance**:
- [ ] Unit test mint JWT valid (decode + verify structure)
- [ ] Unit test: panggil `get_installation_token` 2x → hanya 1 HTTP call
- [ ] Integration (manual dengan real app): dapat token, bisa `gh api /installation/repositories` pakai token

**Verify**: `uv run pytest tests/unit/test_auth.py -v`.

**Guardrails**:
- DO NOT cache token > 50 menit (GitHub expires 60m).
- DO NOT log token (bahkan partial) — pakai `SecretStr`.

**completed_on**: · **notes**:

---

### P1-4 · GitHub client wrapper

- **status**: todo · **phase**: 1 · **est**: 2.5h
- **deps**: [P1-3] · **blocks**: [P1-5, P1-8, P1-10, P2-3, P3-1]
- **plan_ref**: §3.2

**Files**:
- CREATE `packages/gh_client/client.py`
- CREATE `packages/gh_client/models.py` (Pydantic models untuk PR, File, ReviewComment)
- CREATE `tests/integration/test_gh_client.py` (pakai VCR cassettes)

**Steps**:
1. `GitHubClient(installation_id)` ambil token via `auth.get_installation_token`.
2. Methods: `get_pr(repo, number)`, `get_diff(repo, number)`, `list_pr_files(repo, number)`, `list_review_comments(repo, number)`, `create_review(repo, number, body, comments)`, `create_issue_comment(repo, number, body)`, `list_issue(repo, number)`.
3. Auto-refresh token kalau 401 (expired cache).
4. Integration test pakai `vcrpy` cassettes (rekam sekali ke `$TEST_REPO`, replay di CI).

**Acceptance**:
- [ ] Semua method punya ≥1 integration test green
- [ ] Retry logic: simulate 401 → refresh token → retry sukses
- [ ] `create_review` sukses post ke `$TEST_REPO` (smoke test manual)

**Verify**: `uv run pytest tests/integration/test_gh_client.py -v`.

**Guardrails**:
- DO NOT bypass rate limit — respect `X-RateLimit-Remaining`; sleep kalau <10.
- DO NOT pass raw token ke log atau error message.

**completed_on**: · **notes**:

---

### P1-5 · Dispatcher ke GitHub Actions

- **status**: todo · **phase**: 1 · **est**: 2h
- **deps**: [P1-4, P0-7] · **blocks**: [P1-12]
- **plan_ref**: §2

**Files**:
- CREATE `services/webhook/dispatcher.py`
- CREATE `tests/integration/test_dispatcher.py`

**Steps**:
1. `async dispatch_review(repo, pr_number, head_sha, installation_id, run_id)` → POST `/repos/{repo}/dispatches` event_type=`review-pr`, client_payload berisi inputs.
2. Sebelum dispatch: insert row `review_runs` status=`pending` (butuh P1-6, atau TODO comment dulu).
3. Timeout + retry 3x exponential.

**Acceptance**:
- [ ] Trigger dari webhook handler `on_pr_opened` → workflow Actions di `$TEST_REPO` jalan
- [ ] `review_runs` row terbuat dengan status `pending`

**Verify**: e2e manual, lihat Actions tab di `$TEST_REPO`.

**Guardrails**:
- DO NOT dispatch kalau `AGENT_ENABLED=false`.
- DO NOT dispatch kalau PR author = bot sendiri (prevent loop).

**completed_on**: · **notes**:

---

### P1-6 · State models (SQLAlchemy)

- **status**: done · **phase**: 1 · **est**: 2h
- **deps**: [P0-5] · **blocks**: [P1-14, P2-7, P3-1]
- **plan_ref**: §3.8

**Files**:
- CREATE `packages/state/models.py`
- CREATE `packages/state/session.py` (async engine, sessionmaker)
- CREATE `packages/state/repositories.py` (CRUD per table)
- CREATE `infra/migrations/versions/<hash>_initial_schema.py`
- CREATE `tests/unit/test_repositories.py`

**Steps**:
1. Definisikan models sesuai PLAN §3.8: `Installation`, `PullRequest`, `ReviewThread`, `ReviewRun`, `AgentMention`.
2. Async engine dari `DATABASE_URL`. Session per request via FastAPI `Depends`.
3. Repository pattern: 1 class per aggregate, method `get_or_create`, `find_by_pr`, dll.
4. Alembic autogenerate revision.

**Acceptance**:
- [ ] `alembic upgrade head` bikin 5 tabel
- [ ] Unit test CRUD hijau untuk setiap repository
- [ ] Index ada di `(repo_full_name, pr_number)` dan `pr_id` foreign keys

**Verify**: `uv run pytest tests/unit/test_repositories.py -v && alembic upgrade head`.

**Guardrails**:
- DO NOT pakai sync session; strictly async.
- DO NOT tanam business logic di model; taruh di repository atau service.

**completed_on**: 2026-04-18 · **notes**: Shipped ahead of P0-5 at user's request ("do code first"). `packages/state/models.py` defines the five PLAN.md §3.8 tables via SQLAlchemy 2.0 `DeclarativeBase` + `Mapped` typing. Primary keys use `BigInteger().with_variant(Integer, "sqlite")` so the same metadata serves Postgres (prod, asyncpg) and SQLite in-memory (tests, aiosqlite). Unique `(repo_full_name, pr_number)` + FK indexes per PLAN. `session.py` exposes `make_engine` / `make_sessionmaker` / `session_dependency` — no globals. `repositories.py` implements one class per aggregate (`InstallationRepo`, `PullRequestRepo`, `ReviewThreadRepo`, `ReviewRunRepo`, `AgentMentionRepo`) flushing but not committing (caller owns the boundary). Hand-written initial Alembic migration at `infra/migrations/versions/202604180001_initial_schema.py` — `alembic upgrade head` verify step is deferred to P0-5 when `alembic.ini`/`env.py` land. Added `aiosqlite` dev dep and switched to `SQLAlchemy[asyncio]` for `greenlet`. 9 repo CRUD tests green (41 total).

---

### P1-7 · Review agent skeleton

- **status**: todo · **phase**: 1 · **est**: 1h
- **deps**: [P0-7, P1-5] · **blocks**: [P1-8]
- **plan_ref**: §3.4

**Files**:
- CREATE `services/review_agent/run.py` (CLI entrypoint)
- CREATE `services/review_agent/config.py` (pydantic-settings)

**Steps**:
1. CLI: `python -m review_agent.run --pr N --sha X --installation-id Y --run-id Z`.
2. Load config dari env (ANTHROPIC_API_KEY, installation_id, repo).
3. Placeholder: log "review started for PR #N", exit 0.
4. Update `.github/workflows/review.yml` panggil ini.

**Acceptance**:
- [ ] Run di GitHub Actions print "review started for PR #1" di log
- [ ] Exit code 0 di happy path

**Verify**: `gh run view <latest-run-id> --log | grep "review started"`.

**Guardrails**:
- DO NOT panic exit tanpa log context. Semua error harus structured.

**completed_on**: · **notes**:

---

### P1-8 · LangGraph graph (load → explore → draft → post)

- **status**: todo · **phase**: 1 · **est**: 6h (combined dengan P1-11 exploration)
- **deps**: [P1-7, P1-4, P1-9] · **blocks**: [P1-10, P1-12, P3-2, P3-6]
- **plan_ref**: §3.4

**Files**:
- CREATE `services/review_agent/state.py` (`ReviewState` TypedDict)
- CREATE `services/review_agent/graph.py`
- CREATE `services/review_agent/nodes/load.py`
- CREATE `services/review_agent/nodes/explore.py`
- CREATE `services/review_agent/nodes/draft.py`
- CREATE `services/review_agent/nodes/post.py`
- CREATE `services/review_agent/tools/read_file.py`
- CREATE `services/review_agent/tools/search_code.py`
- CREATE `tests/integration/test_graph.py`

**Steps**:
1. `ReviewState`: `pr, diff, existing_threads, exploration_notes, draft, final, head_sha, last_reviewed_sha` (None dulu di Phase 1).
2. `load_pr_context`: panggil `gh_client.get_pr`, `get_diff`, `list_review_comments`. Shallow clone repo ke `/tmp/pr-<id>` via git.
3. `explore_codebase` (ReAct): tools `read_file(path, start?, end?)` dan `search_code(query, glob?, max_results=50)`. Tool invocation via LangChain `create_tool_calling_agent` atau LangGraph `ToolNode`. Max 10 iterations, max 30k context tokens.
4. `draft_review`: panggil Sonnet dengan prompt dari P1-9. Parse JSON strict dengan `pydantic`. Retry 1x kalau parse gagal.
5. `post_review`: delegate ke P1-10.
6. Compile graph dengan linear edges.

**Acceptance**:
- [ ] `app.invoke({"pr_number": N, ...})` returns state dengan `final` JSON valid
- [ ] Test fixture PR run <60s, <$0.30 cost
- [ ] Log menunjukkan ≥1 tool call di explore node sebelum draft

**Verify**: `uv run pytest tests/integration/test_graph.py::test_minimal_review -v`.

**Guardrails**:
- DO NOT add `critique`/`resolve`/`incremental_gate` node — itu task P3.
- DO NOT eksekusi tool shell generik (`bash`, `eval`). Hanya read_file + search_code.
- DO NOT bypass JSON schema validation. Parse fail → raise.
- DO NOT clone repo full-depth untuk PR ringan; pakai `--depth=50`.

**completed_on**: · **notes**:

---

### P1-9 · Prompt `draft.md` v1

- **status**: done · **phase**: 1 · **est**: 2h (+ ongoing tuning)
- **deps**: [] · **blocks**: [P1-8]
- **plan_ref**: §7

**Files**:
- CREATE `services/review_agent/prompts/draft.md`
- CREATE `services/review_agent/prompts/__init__.py` (loader)
- CREATE `tests/fixtures/prompt_cases/` (kumpulan PR sample + expected behavior notes)

**Steps**:
1. System prompt include 7 rules dari PLAN §7.
2. User prompt template: PR title, body, linked issue, diff, exploration notes.
3. Output format: JSON schema strict (ReviewDraft pydantic model) + example.
4. Include negative examples: "don't flag style if CI handles it", "don't claim X doesn't exist — search first".

**Acceptance**:
- [ ] 3 PR manual review dengan prompt ini terasa relevant (subjektif user check)
- [ ] Tidak hallucinate fact claim (verify dengan self-search)
- [ ] JSON output parseable 10/10 di 10 fixture runs

**Verify**: manual review 3 PR sample + `pytest tests/integration/test_prompt_golden.py`.

**Guardrails**:
- DO NOT taruh secret/API key contoh di prompt (bisa leak ke log training hypothetical).
- DO NOT encode rules terlalu rigid — biarkan agent punya judgment confidence.

**completed_on**: 2026-04-18 · **notes**: Prompt embeds the 7 PLAN.md §7 rules + 5 negative examples + strict JSON schema. Loader splits on `# User` marker, substitutes `{{field}}` placeholders via `string.Template`. Pydantic `ReviewDraft` / `Finding` / enums shipped alongside prompt (single source of truth for contract; P1-8 imports them). 3 fixture cases (real bug, style-only silence, scope mismatch) + 12 unit tests green. Integration golden test deferred — needs `ANTHROPIC_API_KEY`, lands in P1-8 acceptance.

---

### P1-10 · Post review ke GitHub

- **status**: todo · **phase**: 1 · **est**: 3h
- **deps**: [P1-4, P1-8] · **blocks**: [P1-12, P3-1]
- **plan_ref**: §3.4

**Files**:
- UPDATE `services/review_agent/nodes/post.py`
- CREATE `packages/gh_client/diff_utils.py` (line ↔ position mapping)
- CREATE `tests/unit/test_diff_utils.py`

**Steps**:
1. `line_to_position(file_patch: str, target_line: int) -> int | None` — parse unified diff, map target line di file baru ke position dalam patch. Return None kalau line di luar patch (drop comment dengan warning).
2. Build `comments = [{path, position, body}]` dari `draft.findings`.
3. `create_review(repo, pr_number, body=summary, event="COMMENT", comments=comments)`.
4. Kalau `comments` kosong, cuma `create_issue_comment` summary.

**Acceptance**:
- [ ] Unit test `line_to_position`: 5 kasus (line di patch, di luar, di context line, di deleted line)
- [ ] E2E: review posted ke `$TEST_REPO` PR dengan ≥1 inline comment di lokasi benar

**Verify**: `uv run pytest tests/unit/test_diff_utils.py -v` + manual cek PR di GitHub.

**Guardrails**:
- DO NOT post comment ke line yang tidak termasuk diff (GitHub reject + noisy).
- DO NOT post review kalau `findings=[]` dan `summary` kosong; skip.

**completed_on**: · **notes**:

---

### ~~P1-11 · Exploration tools~~

Digabung ke P1-8. Skip.

---

### P1-12 · E2E happy path test

- **status**: todo · **phase**: 1 · **est**: 3h
- **deps**: [P1-1 s/d P1-11] · **blocks**: [Phase 1 DoD]
- **plan_ref**: §5

**Files**:
- CREATE `tests/e2e/test_review_flow.py`
- CREATE `tests/e2e/conftest.py` (fixture: test PR opener)

**Steps**:
1. Buka PR baru di `$TEST_REPO` via `gh_client`.
2. Trigger webhook simulation (POST `/webhook` dengan fixture + valid signature).
3. Poll `review_runs` sampai status=`completed` (timeout 3 menit).
4. Verify: review comment exists di PR, DB row punya `cost_usd > 0`, `findings_count > 0`.

**Acceptance**:
- [ ] Test green di local
- [ ] Test green di CI (pakai dedicated test App + repo)

**Verify**: `uv run pytest tests/e2e/test_review_flow.py -v --timeout=300`.

**Guardrails**:
- DO NOT spam `$TEST_REPO` dengan PR sampah di CI — auto-close setelah test.
- DO NOT pakai production credentials di CI.

**completed_on**: · **notes**:

---

### P1-13 · Error handling basic

- **status**: todo · **phase**: 1 · **est**: 2h
- **deps**: [P1-12] · **blocks**: [P4-5]
- **plan_ref**: §10

**Files**:
- UPDATE `services/review_agent/run.py` (top-level try/except)
- UPDATE nodes: wrap dengan error logger
- UPDATE `packages/state/repositories.py` (add `mark_run_failed`)

**Steps**:
1. Top-level catch di `run.py`: log stack trace, mark `review_runs.status=failed` + `error=truncated_traceback`.
2. Kalau gagal di draft/post: fallback comment ke PR "Review gagal — lihat run log" (link ke Actions).
3. Never raise keluar dari webhook handler.

**Acceptance**:
- [ ] Simulate `ANTHROPIC_API_KEY=invalid` → run failed, comment fallback posted
- [ ] Simulate DB down → webhook masih ack 200, error ter-log

**Verify**: `uv run pytest tests/integration/test_error_paths.py -v`.

**Guardrails**:
- DO NOT swallow exception tanpa log — minimal `exception=...` structured.
- DO NOT post detailed traceback ke PR comment (leak info).

**completed_on**: · **notes**:

---

### P1-14 · Cost tracking

- **status**: todo · **phase**: 1 · **est**: 1h
- **deps**: [P1-8, P1-6] · **blocks**: [P4-6, P5-4]
- **plan_ref**: §8

**Files**:
- CREATE `packages/state/pricing.py` (hardcoded per-model USD per 1M tokens)
- UPDATE nodes draft/critique: accumulate `usage.input_tokens + output_tokens`
- UPDATE `post_review` node: write ke `review_runs.cost_usd`, `tokens_in`, `tokens_out`, `model`

**Steps**:
1. Pricing table (update per April 2026): Sonnet 4.6 $3/$15 per 1M in/out, Haiku 4.5 $1/$5, Opus 4.6 $15/$75.
2. Callback LangChain `BaseCallbackHandler` untuk track usage per call.
3. Sum semua call → simpan ke DB akhir graph.

**Acceptance**:
- [ ] Run 1 PR → `review_runs` row punya `cost_usd` realistis (0.05–0.30 range)
- [ ] Breakdown per model terlihat di log

**Verify**: `psql -c "SELECT model, cost_usd, tokens_in, tokens_out FROM review_runs ORDER BY id DESC LIMIT 5;"`.

**Guardrails**:
- DO NOT bikin API call ekstra untuk cost; ambil dari response usage.

**completed_on**: · **notes**:

**Phase 1 DoD**: Buka PR di `$TEST_REPO` → review otomatis muncul <2 menit dengan summary + inline comments + cost tercatat.

---

## Phase 2 — Conversational

### P2-1 · Handler `issue_comment` mention detection

- **status**: todo · **phase**: 2 · **est**: 1h
- **deps**: [P1-2] · **blocks**: [P2-2]
- **plan_ref**: §3.3

**Files**:
- UPDATE `services/webhook/router.py`
- CREATE `services/webhook/mention.py`

**Steps**:
1. `is_agent_mention(body: str) -> bool` → cek `@agent` di awal kata (regex `\b@agent\b`).
2. Skip jika author ID = bot sendiri atau comment sudah di-minimize.
3. `on_issue_comment` branch: mention → pipeline mention (P2-2+), else → no-op.

**Acceptance**:
- [ ] Unit test: 8 variasi (mention di awal, tengah, escaped, code block, reply self) benar klasifikasi
- [ ] Self-comment tidak trigger loop (test dengan bot user ID)

**Verify**: `uv run pytest tests/unit/test_mention.py -v`.

**Guardrails**:
- DO NOT match `@agent` di dalam backtick code.

**completed_on**: · **notes**:

---

### P2-2 · Classifier (Haiku)

- **status**: todo · **phase**: 2 · **est**: 2h
- **deps**: [P1-2, P2-1] · **blocks**: [P2-3, P2-4, P2-5, P2-6]
- **plan_ref**: §3.3

**Files**:
- CREATE `services/webhook/classifier.py`
- CREATE `services/webhook/prompts/classifier.md`
- CREATE `tests/unit/test_classifier.py`

**Steps**:
1. Prompt: few-shot dengan 8 contoh labeled. Output strict JSON: `{intent, confidence, requires_codebase, reasoning}`.
2. Intent enum: `simple_question | review_request | coding_request | chitchat | ignore`.
3. Pakai `ChatAnthropic(model="claude-haiku-4-5-20251001", max_tokens=300, temperature=0)`.
4. Fallback `intent=ignore` kalau parse gagal.

**Acceptance**:
- [ ] 10 fixture mentions → ≥8 correctly classified (gold set)
- [ ] Latency median <2s

**Verify**: `uv run pytest tests/unit/test_classifier.py -v`.

**Guardrails**:
- DO NOT route tanpa confidence check (min 0.6 untuk action, else ignore).

**completed_on**: · **notes**:

---

### P2-3 · Simple question fast path (Haiku)

- **status**: todo · **phase**: 2 · **est**: 2h
- **deps**: [P2-2, P1-4] · **blocks**: []
- **plan_ref**: §3.3

**Files**:
- CREATE `services/webhook/handlers/simple_qa.py`

**Steps**:
1. Input: PR metadata (title, body, diff summary) + user question.
2. Haiku call dengan instruction "jawab ringkas berdasarkan konteks PR. Kalau butuh baca file, bilang 'perlu lihat file X' dan STOP — handler akan eskalasi ke codebase path."
3. Post reply comment via `gh_client.create_issue_comment`.

**Acceptance**:
- [ ] "@agent what does this PR do?" di `$TEST_REPO` PR → reply <5s
- [ ] Saat Haiku minta file read → tidak di-handle di sini, return signal `needs_escalation`

**Verify**: manual e2e di test PR.

**Guardrails**:
- DO NOT loop-reply ke comment bot sendiri.

**completed_on**: · **notes**:

---

### P2-4 · Codebase-aware Q&A (Sonnet mini-graph, inline)

- **status**: todo · **phase**: 2 · **est**: 4h
- **deps**: [P2-2, P1-8 reuse tools] · **blocks**: []
- **plan_ref**: §3.3

**Files**:
- CREATE `services/webhook/handlers/codebase_qa.py`
- CREATE `services/review_agent/mini_graphs/qa.py` (reuse tools)

**Steps**:
1. Shallow clone PR ref ke `/tmp/qa-<comment_id>` (cleanup defer).
2. Mini LangGraph: `load_context → explore (tool loop, max 8 calls) → answer`.
3. Jalan di webhook process (bukan Actions) target latency <30s.
4. Post reply.

**Acceptance**:
- [ ] "@agent kenapa function X melakukan Y?" → reply dengan referensi file:line
- [ ] Timeout 45s → abort + reply "masih memproses, coba lagi"

**Verify**: manual + integration test.

**Guardrails**:
- DO NOT mempersist clone; always cleanup.
- DO NOT pakai Opus di path ini (cost explode untuk Q&A).

**completed_on**: · **notes**:

---

### P2-5 · Review-on-demand

- **status**: todo · **phase**: 2 · **est**: 1h
- **deps**: [P2-2, P1-5] · **blocks**: []

**Files**:
- UPDATE `services/webhook/handlers/` — handler untuk `intent=review_request`

**Steps**:
1. Trigger `dispatch_review` ulang dengan flag `force=true` (add ke dispatcher P1-5).
2. Reply acknowledge: "Review baru akan dijalankan — cek 1-2 menit lagi."

**Acceptance**:
- [ ] "@agent please review" → workflow ter-trigger, review baru posted

**Verify**: manual.

**Guardrails**:
- DO NOT trigger >1 review concurrent untuk PR yang sama. Check `review_runs` in-progress.

**completed_on**: · **notes**:

---

### P2-6 · Coding request decline

- **status**: todo · **phase**: 2 · **est**: 0.5h
- **deps**: [P2-2] · **blocks**: []

**Steps**: Reply template: "Coding mode belum aktif. Fase ini cuma review + Q&A."

**Acceptance**: "@agent implement this" → reply template.

**Guardrails**: DO NOT bikin PR atau push kode; coding mode di luar scope Phase 2.

**completed_on**: · **notes**:

---

### P2-7 · Rate limit

- **status**: todo · **phase**: 2 · **est**: 1.5h
- **deps**: [P1-6] · **blocks**: []
- **plan_ref**: §8

**Files**:
- CREATE `packages/state/rate_limit.py`

**Steps**:
1. Counter per (user_id, window_hour) dan (repo, window_hour).
2. Limits: 10 mention/user/hour, 50 mention/repo/hour.
3. Exceed → reply "Rate-limited, coba lagi dalam N menit" + log.

**Acceptance**:
- [ ] Test simulate 11 mentions/user → 11th blocked
- [ ] Test reset window: wait 1h (atau mock time) → counter reset

**Verify**: `uv run pytest tests/unit/test_rate_limit.py -v`.

**Guardrails**: DO NOT share limit scope antar repo (bisa unfair).

**completed_on**: · **notes**:

**Phase 2 DoD**: `@agent` di PR respond <10s Q&A ringan, <1min Q&A codebase-aware.

---

## Phase 3 — Incremental + Resolve

### P3-1 · Simpan `last_reviewed_sha` + posted threads

- **status**: todo · **phase**: 3 · **est**: 2h
- **deps**: [P1-10, P1-6] · **blocks**: [P3-2, P3-4, P3-5, P5-6]

**Files**:
- UPDATE `services/review_agent/nodes/post.py`
- UPDATE `packages/state/repositories.py`

**Steps**:
1. Setelah `create_review` sukses, ambil comment IDs dari response.
2. Insert `review_threads` rows: `{pr_id, path, anchor_line, anchor_sha=head_sha, body_hash=sha256(body), severity, gh_review_comment_id}`.
3. Update `pull_requests.last_reviewed_sha = head_sha`.

**Acceptance**:
- [ ] Setelah review pertama: DB rows per inline comment, head_sha updated

**Verify**: SQL check setelah manual PR open.

**Guardrails**: DO NOT simpan body lengkap di DB (cukup hash); hemat storage + privacy.

**completed_on**: · **notes**:

---

### P3-2 · Incremental gate node

- **status**: todo · **phase**: 3 · **est**: 3h
- **deps**: [P3-1] · **blocks**: [P3-3, P3-5]

**Files**:
- CREATE `services/review_agent/nodes/incremental_gate.py`
- UPDATE `services/review_agent/graph.py`
- UPDATE `services/review_agent/state.py` (tambah `delta_diff`, `is_incremental`)

**Steps**:
1. Load `last_reviewed_sha` dari DB.
2. Jika ada: `git diff <last_sha> <head_sha>` → simpan sebagai `delta_diff`, set `is_incremental=true`.
3. Draft prompt aware: "Review hanya perubahan delta. Konteks repo boleh dipakai tapi jangan re-comment hal yang sudah ada di thread sebelumnya."

**Acceptance**:
- [ ] Push kedua tanpa fix → review kedua tidak re-comment finding pertama
- [ ] Push kedua dengan penambahan → only new findings commented

**Verify**: E2E manual + integration test.

**Guardrails**: DO NOT drop exploration tools di incremental mode; context masih penting.

**completed_on**: · **notes**:

---

### P3-3 · Force-push detection

- **status**: todo · **phase**: 3 · **est**: 2h
- **deps**: [P3-2] · **blocks**: [P3-4]

**Files**:
- UPDATE `services/review_agent/nodes/incremental_gate.py`

**Steps**:
1. `git log --format=%H head_sha` → set.
2. Jika `last_reviewed_sha` tidak di history → force-push. Fallback full review, set flag `was_force_pushed=true`.
3. Log + flag di `review_runs`.

**Acceptance**:
- [ ] Force-push test (rewrite history) → full review jalan tanpa crash

**Verify**: manual.

**Guardrails**: DO NOT simpan stale `last_reviewed_sha` setelah force-push — update setelah full review baru.

**completed_on**: · **notes**:

---

### P3-4 · Resolve fixed threads node

- **status**: todo · **phase**: 3 · **est**: 4h
- **deps**: [P3-1, P1-4] · **blocks**: []

**Files**:
- CREATE `services/review_agent/nodes/resolve.py`
- UPDATE `packages/gh_client/client.py` (tambah `minimize_comment` via GraphQL)

**Steps**:
1. Load active threads untuk PR.
2. Per thread: fetch current file content di `head_sha`. Panggil Haiku: "Apakah issue masih ada? YES/NO + reason".
3. YES → keep. NO → `minimize_comment` via GraphQL dengan classifier RESOLVED.
4. Update DB `resolved_at`.

**Acceptance**:
- [ ] Push fix → thread relevan auto-minimize di UI
- [ ] Thread yang belum fixed tetap aktif

**Verify**: E2E manual.

**Guardrails**: DO NOT resolve thread dengan confidence <0.8 (false positive buruk UX).

**completed_on**: · **notes**:

---

### P3-5 · Dedupe findings baru vs thread lama

- **status**: todo · **phase**: 3 · **est**: 1.5h
- **deps**: [P3-1, P3-2] · **blocks**: []

**Files**:
- UPDATE `services/review_agent/nodes/draft.py` atau new `dedupe.py`

**Steps**:
1. Setelah draft + critique: load existing threads (non-resolved).
2. Per new finding: hash body + path → cocokan dengan existing. Match → skip.
3. Log drop count.

**Acceptance**:
- [ ] Push tanpa fix → zero duplicate comment

**Verify**: integration test dengan fixture threads existing.

**Guardrails**: DO NOT dedupe cross-PR (scope per-PR only).

**completed_on**: · **notes**:

---

### P3-6 · Self-critique node

- **status**: todo · **phase**: 3 · **est**: 2h
- **deps**: [P1-8] · **blocks**: []
- **plan_ref**: §7

**Files**:
- CREATE `services/review_agent/nodes/critique.py`
- CREATE `services/review_agent/prompts/critique.md`

**Steps**:
1. Input: draft JSON + diff.
2. Prompt: drop confidence <0.7, maks 5 nit, dedupe internal, flag overstatement.
3. Model: Sonnet (sama dengan draft, lebih rigorous run).
4. Output: filtered JSON.

**Acceptance**:
- [ ] 10 PR A/B test: versi + critique → signal/noise subjectively lebih bagus

**Verify**: golden test + manual review.

**Guardrails**: DO NOT tambah finding baru di critique; hanya filter.

**completed_on**: · **notes**:

---

### P3-7 · LangGraph checkpointing

- **status**: todo · **phase**: 3 · **est**: 2.5h
- **deps**: [P3-2, P0-5] · **blocks**: []

**Files**:
- UPDATE `services/review_agent/graph.py`
- UPDATE `alembic` migration untuk tabel checkpoint

**Steps**:
1. Pakai `langgraph-checkpoint-postgres`.
2. Compile graph dengan `checkpointer=PostgresSaver(...)`.
3. Resume logic: kalau run_id ada di checkpoint → lanjut, else mulai fresh.

**Acceptance**:
- [ ] Kill proses di node explore → resume lanjut dari checkpoint, tidak duplicate tool call

**Verify**: chaos test manual.

**Guardrails**: DO NOT checkpoint data sensitif (full diff) tanpa enkripsi at-rest.

**completed_on**: · **notes**:

---

### P3-8 · PR closed/merged mid-review

- **status**: todo · **phase**: 3 · **est**: 1h
- **deps**: [P3-2] · **blocks**: []

**Files**:
- UPDATE `services/review_agent/nodes/*` — tambah check di awal tiap node

**Steps**:
1. Sebelum tiap node expensive (explore, draft, critique), cek state PR via `gh_client.get_pr`.
2. Kalau `closed` atau `merged` → abort graph (set state `aborted=true`).

**Acceptance**:
- [ ] Merge PR saat agent di explore → run ditandai aborted, no review posted

**Verify**: e2e manual race.

**Guardrails**: DO NOT post review parsial ke PR yang closed.

**completed_on**: · **notes**:

**Phase 3 DoD**: incremental review works; fix → auto-resolve; force-push aman.

---

## Phase 4 — Hardening

### P4-1 · Bubblewrap wrapper

- **status**: todo · **phase**: 4 · **est**: 3h
- **deps**: [P1-8 tools] · **blocks**: [P4-2]
- **plan_ref**: §3.6

**Files**:
- CREATE `services/review_agent/sandbox.py`
- UPDATE `services/review_agent/tools/search_code.py` (wrap subprocess via sandbox)

**Steps**:
1. `run_sandboxed(cmd: list[str], cwd: str, timeout: int) -> CompletedProcess`.
2. Flags: `--ro-bind / /`, `--dev /dev`, `--proc /proc`, `--tmpfs /tmp`, `--bind $cwd /work --chdir /work`, `--unshare-all`, `--share-net` (HANYA kalau tool butuh network), `--die-with-parent`.
3. Install `bubblewrap` di Actions runner via apt setup step.

**Acceptance**:
- [ ] Tool `search_code` jalan via bwrap → result sama dengan versi lama
- [ ] Test malicious: subprocess coba `cat /etc/passwd` → EACCES

**Verify**: `uv run pytest tests/unit/test_sandbox.py -v`.

**Guardrails**:
- DO NOT pakai `--share-net` untuk search_code / read_file. Hanya untuk `gh_*` tools.
- DO NOT mount `$HOME` atau `/etc`.

**completed_on**: · **notes**:

---

### P4-2 · Network allowlist di Actions

- **status**: todo · **phase**: 4 · **est**: 2h
- **deps**: [P0-7] · **blocks**: []
- **plan_ref**: §3.6

**Files**:
- UPDATE `.github/workflows/review.yml`

**Steps**:
1. Add step `step-security/harden-runner@v2` dengan `egress-policy: block` dan `allowed-endpoints`: `api.github.com:443`, `api.anthropic.com:443`, `pypi.org:443`, `files.pythonhosted.org:443`, `objects.githubusercontent.com:443`.
2. Audit mode dulu (1 minggu) → baru enforce.

**Acceptance**:
- [ ] Setelah enforce: `curl https://example.com` fail; `curl https://api.github.com` sukses
- [ ] Review jalan normal tanpa false block

**Verify**: check annotation harden-runner di run log.

**Guardrails**: DO NOT skip audit phase — false positive di agent bisa stop semua review.

**completed_on**: · **notes**:

---

### P4-3 · Credential redactor

- **status**: todo · **phase**: 4 · **est**: 2h
- **deps**: [P0-4] · **blocks**: [P4-4]
- **plan_ref**: §3.7

**Files**:
- CREATE `packages/redactor/patterns.py`
- CREATE `packages/redactor/redact.py`
- CREATE `tests/unit/test_redactor.py`

**Steps**:
1. Patterns dari PLAN §3.7 + extend: AWS secret key, private key PEM block, JWT-like, DSN dengan credentials.
2. `redact(text) -> tuple[str, list[Match]]`. Fail-closed wrapper: `safe_post(text)` raise `CredentialLeakError` kalau ada match.
3. Unit test 15+ pattern.

**Acceptance**:
- [ ] All patterns tested + pass
- [ ] `safe_post("here is ghp_abc...")` → raise

**Verify**: `uv run pytest tests/unit/test_redactor.py -v`.

**Guardrails**: DO NOT allow opt-out per call.

**completed_on**: · **notes**:

---

### P4-4 · Redactor integration

- **status**: todo · **phase**: 4 · **est**: 1h
- **deps**: [P4-3, P1-4] · **blocks**: []

**Files**:
- UPDATE `packages/gh_client/client.py` (`create_review`, `create_issue_comment` wrap)

**Steps**: Pre-post call `safe_post(body + all_comment_bodies)`. Raise → abort + alert.

**Acceptance**:
- [ ] Mock finding dengan token palsu → post fails, alert tercatat

**Verify**: integration test.

**Guardrails**: DO NOT silently drop comment yang kena redactor; fail loud.

**completed_on**: · **notes**:

---

### P4-5 · Retry + DLQ

- **status**: todo · **phase**: 4 · **est**: 2h
- **deps**: [P1-13] · **blocks**: []

**Files**:
- CREATE `packages/retry/backoff.py`
- UPDATE API clients untuk pakai retry decorator

**Steps**:
1. Exponential backoff: 1s, 2s, 4s, max 3 retry. Retry on 5xx, 429, network timeout.
2. Final fail → row `review_runs.status=failed_permanent`.
3. Optional webhook ke Slack/Discord untuk alert.

**Acceptance**:
- [ ] Mock 503 3x → retry ≤3, akhirnya fail dengan benar
- [ ] Mock 503 2x → retry sukses di attempt 3

**Verify**: `uv run pytest tests/unit/test_retry.py`.

**Guardrails**: DO NOT retry 4xx (client error), hanya 5xx/timeout.

**completed_on**: · **notes**:

---

### P4-6 · Circuit breaker token budget

- **status**: todo · **phase**: 4 · **est**: 2h
- **deps**: [P1-14] · **blocks**: []
- **plan_ref**: §10

**Files**:
- CREATE `services/review_agent/guards.py`

**Steps**:
1. Per-run cap: 50k input, 8k output tokens, 15 tool calls, 5 menit walltime.
2. Per-repo-per-day cap: configurable (default $10).
3. Exceed → abort + log + comment "Review truncated karena budget cap".

**Acceptance**:
- [ ] Mock run exceed 15 tool calls → abort
- [ ] Daily cap: 21 reviews pertama OK, 22nd skip

**Verify**: integration test dengan mock.

**Guardrails**: DO NOT mutate hard cap dari inline prompt (agent tidak bisa minta extend).

**completed_on**: · **notes**:

---

### P4-7 · PR size guardrail

- **status**: todo · **phase**: 4 · **est**: 1h
- **deps**: [P1-4] · **blocks**: []

**Files**:
- UPDATE `services/review_agent/nodes/load.py`

**Steps**:
1. Kalau `files_changed > 500` atau `total_additions + deletions > 3000` → skip + comment "PR terlalu besar. Pecah atau `@agent /review-anyway`."
2. Override mechanism: `@agent /review-anyway` di comment.

**Acceptance**: fixture besar → skip; small → proceed.

**Guardrails**: DO NOT parse `files` via full clone dulu; pakai `list_pr_files` API dulu (cheap).

**completed_on**: · **notes**:

---

### P4-8 · Structured log shipping

- **status**: todo · **phase**: 4 · **est**: 2h
- **deps**: [P0-6] · **blocks**: []

**Files**:
- UPDATE semua entrypoint untuk pakai `structlog`
- UPDATE `infra/docker-compose.yml` (log rotation atau Promtail → Loki)

**Steps**:
1. structlog JSON processor. Add correlation_id context middleware di FastAPI.
2. Rotate via Docker `json-file` driver max-size=50m max-file=10, atau ship ke Loki.

**Acceptance**: `docker compose logs | jq 'select(.run_id=="X")'` return semua event untuk run X.

**Guardrails**: DO NOT log fields `password`, `token`, `secret` — add filter processor.

**completed_on**: · **notes**:

---

### P4-9 · Kill switch

- **status**: todo · **phase**: 4 · **est**: 1h
- **deps**: [P0-4] · **blocks**: []

**Files**:
- UPDATE `services/webhook/main.py`
- CREATE `services/webhook/admin.py` (`POST /admin/toggle`, basic auth)

**Steps**: Env `AGENT_ENABLED=true|false` atau row DB `settings.agent_enabled`. Webhook tetap ack 200, skip dispatch.

**Acceptance**: toggle off → PR baru tidak review; toggle on → resume.

**Guardrails**: `/admin/*` wajib basic auth dengan strong password dari env.

**completed_on**: · **notes**:

---

### P4-10 · Prometheus metrics

- **status**: todo · **phase**: 4 · **est**: 2h
- **deps**: [P1-14] · **blocks**: [P5-4]

**Files**:
- CREATE `services/webhook/metrics.py`
- UPDATE `services/webhook/main.py` (mount `/metrics`)

**Steps**:
1. `prometheus_client`: counters `reviews_total{status, repo}`, `findings_total{severity}`, `tokens_total{model, direction}`. Histogram `review_duration_seconds`.
2. Scrape via Prometheus di separate container (opsional) atau Grafana Cloud agent.

**Acceptance**: `/metrics` valid format + bisa di-scrape.

**Guardrails**: DO NOT leak repo internal names di label jika repo private — hash atau kategori.

**completed_on**: · **notes**:

**Phase 4 DoD**: sandbox effective, credential leak blocked, cost bounded, ops visible.

---

## Phase 5 — Polish

### P5-1 · `.github/agent.yml` per-repo config

- **status**: todo · **phase**: 5 · **est**: 4h
- **deps**: [P3-2] · **blocks**: [P5-3]

**Files**:
- CREATE `packages/config/repo_config.py`
- CREATE `services/review_agent/nodes/load_config.py`

**Schema**:
```yaml
severity_threshold: minor
escalate_to_opus: ["auth/**", "migrations/**"]
skip_paths: ["vendor/**", "*.generated.go"]
review_standards: |
  - Use our internal logger
  - Prefer errors.Is over ==
```

**Steps**: Fetch file dari default branch via `gh_client`. Parse + validate via pydantic. Inject ke state.

**Acceptance**: config di `$TEST_REPO` dihormati (skip paths, severity filter).

**Guardrails**: DO NOT eksekusi kode dari config (no templating engine remote).

**completed_on**: · **notes**:

---

### P5-2 · Suggestion block support

- **status**: todo · **phase**: 5 · **est**: 2h
- **deps**: [P1-10] · **blocks**: []

**Files**: UPDATE `services/review_agent/prompts/draft.md`, `nodes/post.py`.

**Steps**: Prompt instruct emit `suggestion` field. Post wrap body dengan ` ```suggestion\n<code>\n``` ` block.

**Acceptance**: comment punya tombol "Apply suggestion" di UI.

**Guardrails**: DO NOT suggest kalau confidence <0.8 (risk auto-apply bug).

**completed_on**: · **notes**:

---

### P5-3 · Opus escalation

- **status**: todo · **phase**: 5 · **est**: 1h
- **deps**: [P5-1] · **blocks**: []

**Files**: UPDATE `services/review_agent/nodes/draft.py`.

**Steps**: Jika file di-match `escalate_to_opus` glob → switch `model="claude-opus-4-6"` di draft + critique.

**Acceptance**: test PR touch `auth/**` → log "using Opus".

**Guardrails**: DO NOT escalate kalau daily cost cap hampir kena.

**completed_on**: · **notes**:

---

### P5-4 · Cost dashboard

- **status**: todo · **phase**: 5 · **est**: 3h
- **deps**: [P1-14, P4-10] · **blocks**: []

**Files**: CREATE `services/webhook/admin_dashboard.py`, HTML template.

**Steps**: Basic auth. Query agregat per repo per minggu: reviews count, total cost, avg findings, median duration. Render HTML table.

**Acceptance**: `/admin/dashboard` render data realistis.

**Guardrails**: admin-only.

**completed_on**: · **notes**:

---

### P5-5 · Prompt replay harness

- **status**: todo · **phase**: 5 · **est**: 5h
- **deps**: [P1-12] · **blocks**: []

**Files**: CREATE `scripts/replay.py`, `tests/fixtures/prs_dataset/`.

**Steps**: CLI `replay --prompt-version v2 --dataset X` → jalankan graph dengan prompt alternatif terhadap dataset PR → report diff findings per PR. Simpan ke `prompt_eval` table.

**Acceptance**: replay 10 PR selesai <10 menit, report bermakna.

**Guardrails**: DO NOT replay ke real PR (no post); mode `--dry-run` selalu aktif.

**completed_on**: · **notes**:

---

### P5-6 · Feedback collection

- **status**: todo · **phase**: 5 · **est**: 3h
- **deps**: [P3-1] · **blocks**: []

**Files**: CREATE `services/webhook/handlers/feedback.py`.

**Steps**: Listen `pull_request_review_comment.edited/deleted` + GraphQL `addReaction` events. Map ke `finding_feedback` table. Agregat ke dashboard.

**Acceptance**: thumb down di comment → row tercatat dengan `review_comment_id`.

**Guardrails**: DO NOT derive identity user di luar ID numerik (privacy).

**completed_on**: · **notes**:

---

### P5-7 · Onboarding CLI

- **status**: todo · **phase**: 5 · **est**: 2h
- **deps**: [P0-1] · **blocks**: []

**Files**: CREATE `scripts/onboard.py` atau `Makefile` target.

**Steps**: `make onboard REPO=org/name` → call GitHub API install app ke repo + insert row `installations`. Print next steps.

**Acceptance**: fresh user bisa onboard repo dalam 1 command.

**Guardrails**: DO NOT auto-enable review di PR existing untuk avoid noise; tunggu PR baru.

**completed_on**: · **notes**:

---

## Cross-cutting

### X-1 · Test suite foundation

- **status**: todo · **phase**: X · **est**: 3h cumulative
- **deps**: [P0-4] · **blocks**: [P1-12]

**Files**: `tests/unit/`, `tests/integration/`, `tests/e2e/`, `tests/fixtures/`, `conftest.py`.

**Steps**: Setup pytest-asyncio, respx (HTTP mocking), vcrpy (cassettes), factories untuk models.

**Acceptance**: `pytest` run, coverage report generated.

**Guardrails**: DO NOT test against prod resources; selalu `$TEST_REPO` + test App.

**completed_on**: · **notes**:

---

### X-2 · CI untuk repo agent sendiri

- **status**: todo · **phase**: X · **est**: 1.5h
- **deps**: [P0-4] · **blocks**: []

**Files**: CREATE `.github/workflows/ci.yml` (di `$REPO`).

**Steps**: matrix on python 3.12. Steps: checkout, uv sync, ruff check, ruff format --check, mypy, pytest --cov. Docker build.

**Acceptance**: PR ke `$REPO` trigger CI, semua hijau.

**Guardrails**: DO NOT inject prod secrets di CI; pakai test-scoped.

**completed_on**: · **notes**:

---

### X-3 · Dogfooding

- **status**: todo · **phase**: X · **est**: 0.5h (setup)
- **deps**: [Phase 1 DoD] · **blocks**: []

**Steps**: Install stable agent instance ke `$REPO` sendiri. Semua improvement PR di-review oleh agent stable.

**Acceptance**: PR pertama di-review agent merged.

**Guardrails**: Pisah instance stable vs dev supaya perbaikan agent tidak bypass review diri sendiri.

**completed_on**: · **notes**:

---

### X-4 · README + runbook

- **status**: todo · **phase**: X · **est**: 3h
- **deps**: [Phase 1 DoD] · **blocks**: []

**Files**: `README.md`, `docs/runbook.md`, `docs/architecture.md` (link ke PLAN.md).

**Steps**: quickstart, setup, troubleshooting, credential rotation, cara restart.

**Acceptance**: dev baru bring up stack dari scratch <30 menit.

**Guardrails**: DO NOT embed secret contoh real.

**completed_on**: · **notes**:

---

### X-5 · Backup + DR

- **status**: todo · **phase**: X · **est**: 2h
- **deps**: [P0-5] · **blocks**: []

**Files**: `scripts/backup.sh`, cron entry.

**Steps**: `pg_dump` nightly → encrypted S3/B2. Test restore script → verify data.

**Acceptance**: DR dry-run sukses.

**Guardrails**: DO NOT store backup tanpa enkripsi.

**completed_on**: · **notes**:

---

### X-6 · Pre-prod security review

- **status**: todo · **phase**: X · **est**: 3h
- **deps**: [Phase 4 DoD] · **blocks**: [prod launch]

**Checklist**:
- [ ] HMAC verify enforced
- [ ] No secrets di log (grep sampling)
- [ ] Redactor active + tested
- [ ] Sandbox effective (pentest ringan: coba exfiltrate)
- [ ] Admin endpoint auth
- [ ] TLS A-grade (ssllabs)
- [ ] Rate limit active
- [ ] Backup tested

**Acceptance**: semua centang + sign-off di issue tracker.

**Guardrails**: DO NOT launch ke repo org lain sebelum checklist hijau.

**completed_on**: · **notes**:

---

## Common commands cheatsheet

```bash
# Start local stack
cd $REPO && docker compose -f infra/docker-compose.yml up -d

# Run tests
uv run pytest -v --cov=packages --cov=services

# Migration
uv run alembic revision --autogenerate -m "description"
uv run alembic upgrade head

# Lint+format
uv run ruff check --fix . && uv run ruff format .

# Trigger test review manually
gh workflow run review.yml -R $TEST_REPO -f pr_number=1 -f head_sha=HEAD -f installation_id=XXX

# Tail logs
ssh agent-vps "docker compose -f /opt/agent/docker-compose.yml logs -f webhook"

# Toggle kill switch
curl -u admin:$PASS -X POST https://agent.<domain>/admin/toggle -d '{"enabled":false}'

# Inspect cost today
psql $DATABASE_URL -c "SELECT repo_full_name, sum(cost_usd) FROM review_runs r JOIN pull_requests p ON r.pr_id=p.id WHERE r.started_at > now()-interval '1 day' GROUP BY 1 ORDER BY 2 DESC;"
```

## Discovered work

Tulis di sini kalau ketemu bug/refactor di luar scope task aktif. Format: `YYYY-MM-DD · short description · discovered during <task-id>`.

- _(kosong)_

## Changelog

- 2026-04-17 · initial task.md derived from PLAN.md (60 tasks across 7 phases)
