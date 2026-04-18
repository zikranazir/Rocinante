# Plan: AI Code Review Agent untuk GitHub

Agent review PR untuk GitHub, arsitektur hybrid (GitHub App + GitHub Actions), stack Python + LangGraph, self-hosted di VPS Docker, read-only strict sandbox, dua mode (auto-review + `@mention` conversational), tiered model (Haiku classifier + Sonnet default + Opus untuk kasus berat).

---

## 1. Keputusan yang sudah dikonfirmasi

| Keputusan | Pilihan |
|---|---|
| Deployment | Hybrid: GitHub App (webhook + state) + GitHub Actions (eksekusi review) |
| Mode | Review otomatis + Conversational (`@agent` mention) |
| Issue tracker | GitHub Issues (gh CLI / REST API) |
| Model routing | Tiered: Haiku (classifier/Q&A ringan) + Sonnet 4.6 (review default) + Opus 4.6 (escalation opsional) |
| Bahasa | Python + LangGraph (pakai `langchain-anthropic` untuk LLM layer) |
| Hosting | VPS sendiri + Docker Compose |
| Security | Read-only ketat: no file write, shell di Bubblewrap sandbox, network allowlist, credential redaction |

---

## 2. Arsitektur tingkat tinggi

```
┌──────────────────┐      webhook      ┌──────────────────────┐
│  GitHub (cloud)  │ ────────────────> │  webhook-receiver    │
│  - App installed │                   │  (FastAPI, VPS)      │
│  - repo events   │ <──── gh API ──── │  - HMAC verify       │
└──────────────────┘                   │  - fast ack          │
        ▲                              │  - classify (Haiku)  │
        │ post review /                │  - dispatch          │
        │ comment                      └──────────┬───────────┘
        │                                         │
        │           workflow_dispatch / RQ worker │
        │                                         ▼
        │                              ┌──────────────────────┐
        │                              │  Review worker       │
        │                              │  (GitHub Actions job)│
        │                              │  - LangGraph agent   │
        │                              │  - bwrap sandbox     │
        └──────────────────────────────│  - Sonnet/Opus       │
                                       └──────────┬───────────┘
                                                  │ state
                                                  ▼
                                       ┌──────────────────────┐
                                       │  Postgres (VPS)      │
                                       │  - PR state          │
                                       │  - threads           │
                                       │  - cost ledger       │
                                       └──────────────────────┘
```

Webhook-receiver = brain tipis: verify, klasifikasi, dispatch. Review berat dipindah ke GitHub Actions agar isolasi kuat dan resource kerja runner dipakai gratis (public repo) atau dibayar per-menit (private). Pola ini sama dengan Upsun yang pakai GitLab CI.

---

## 3. Komponen detail

### 3.1 GitHub App

Permissions minimum:
- `contents: read` — clone repo untuk eksplorasi
- `pull_requests: write` — post review, inline comments, resolve threads
- `issues: read` + `write` — baca issue tertaut, reply `@mention`
- `metadata: read` — default
- `checks: write` — opsional, tampilkan status "Review in progress"

Event subscriptions:
- `pull_request` (opened, synchronize, reopened, ready_for_review)
- `issue_comment` (created) — untuk `@agent` di PR
- `pull_request_review_comment` (created) — untuk `@agent` di inline thread

App dibuat di `github.com/settings/apps` (atau organization). Private key disimpan di VPS (`/etc/agent/github-app.pem`, chmod 600).

### 3.2 Webhook receiver (FastAPI)

```
services/webhook/
├── main.py          # FastAPI app, /webhook endpoint
├── verify.py        # HMAC signature verification
├── router.py        # event → handler mapping
├── classifier.py    # Haiku-based intent classification
├── dispatcher.py    # kirim ke GitHub Actions or worker langsung
├── github_client.py # Octokit equivalent (pakai PyGithub / httpx)
└── config.py
```

Pola: `POST /webhook` → verify → 202 Accepted dalam <1s → background task via `asyncio.create_task` (atau RQ/Celery kalau trafik naik).

### 3.3 Classifier (Haiku, fast path)

Dipanggil saat `issue_comment` atau `pull_request_review_comment` disebut `@agent`.

Output JSON ketat:
```json
{
  "intent": "simple_question | review_request | coding_request | chitchat | ignore",
  "confidence": 0.0-1.0,
  "requires_codebase": true/false
}
```

- `simple_question` + tidak butuh codebase → jawab langsung dengan Haiku (posted inline, <5 detik).
- `simple_question` + butuh codebase ringan → Sonnet dengan read-only gh tools.
- `review_request` → dispatch ke Actions (Sonnet).
- `coding_request` → tolak dulu (scope coding mode tidak diambil di fase ini).

### 3.4 Review agent (LangGraph, di GitHub Actions)

Graph state machine:

```
START
  │
  ▼
load_pr_context ─────── ambil PR metadata, diff, existing threads, last_reviewed_sha
  │
  ▼
load_issue_context ──── parse "Closes #123" dari PR body, fetch issue via gh
  │
  ▼
incremental_gate ────── if last_reviewed_sha exists:
  │                       compute diff(last_reviewed_sha..head_sha)
  │                       load previously posted threads
  │
  ▼
explore_codebase ┐      tool-loop (ReAct):
  │              │ tools: read_file, search_code (ripgrep), list_files,
  │              │        get_symbol_definition, read_tests, gh_issue_view
  │              │ bound: max 15 iterations, max 50k tokens context
  │              ▼
draft_review ────────── generate JSON:
  │                       { summary, findings: [{path, line, severity, body,
  │                                               suggestion?, confidence}] }
  │                       severity: critical | major | minor | nit | praise
  │
  ▼
self_critique ───────── second pass (Sonnet):
  │                       - drop findings with confidence < 0.7
  │                       - drop nits if >5 already
  │                       - dedupe against existing threads
  │
  ▼
resolve_fixed ───────── for each existing thread:
  │                       is the reported issue still present in HEAD?
  │                       → mark for resolution via GraphQL minimizeComment
  │
  ▼
post_review ─────────── create PR review (event=COMMENT) + inline comments
  │                     + summary via issue comment
  │                     persist state to Postgres
  │
  ▼
END
```

Implementasi singkat (pseudocode LangGraph):

```python
from langgraph.graph import StateGraph, END
from langchain_anthropic import ChatAnthropic

sonnet = ChatAnthropic(model="claude-sonnet-4-6", max_tokens=8000)

class ReviewState(TypedDict):
    pr: dict
    diff: str
    existing_threads: list
    issue_context: str | None
    exploration_notes: list[str]
    draft: dict | None
    final: dict | None
    last_reviewed_sha: str | None

graph = StateGraph(ReviewState)
graph.add_node("load_pr", load_pr_context)
graph.add_node("load_issue", load_issue_context)
graph.add_node("explore", explore_codebase_react)
graph.add_node("draft", draft_review)
graph.add_node("critique", self_critique)
graph.add_node("resolve", resolve_fixed_threads)
graph.add_node("post", post_review)

graph.set_entry_point("load_pr")
graph.add_edge("load_pr", "load_issue")
graph.add_edge("load_issue", "explore")
graph.add_edge("explore", "draft")
graph.add_edge("draft", "critique")
graph.add_edge("critique", "resolve")
graph.add_edge("resolve", "post")
graph.add_edge("post", END)

app = graph.compile(checkpointer=PostgresSaver(...))  # LangGraph checkpointing
```

### 3.5 Tool set (read-only)

Semua tool dibungkus function-calling dengan schema ketat. Tidak ada `write_file`, `edit_file`, `run_shell` generik.

| Tool | Implementasi | Sandbox |
|---|---|---|
| `read_file(path, start_line?, end_line?)` | Python native | chroot ke working copy |
| `search_code(query, glob?, max_results=50)` | `rg` via subprocess | bwrap |
| `list_files(dir, max_depth=2)` | `find` via subprocess | bwrap |
| `get_symbol_definition(name, lang)` | ripgrep + heuristic (atau tree-sitter kalau mau serius) | bwrap |
| `gh_pr_view(number, fields)` | `gh pr view` | bwrap + network: api.github.com |
| `gh_issue_view(number, fields)` | `gh issue view` | bwrap + network: api.github.com |
| `web_search(query)` | Tavily API atau Brave API | network: specific endpoint |

### 3.6 Sandbox (Bubblewrap)

Setiap shell-based tool dijalankan via `bwrap`:

```bash
bwrap \
  --ro-bind / / \
  --dev /dev --proc /proc --tmpfs /tmp \
  --bind $WORKING_COPY /work --chdir /work \
  --unshare-all --share-net \
  --die-with-parent \
  --setenv PATH /usr/bin:/bin \
  -- $CMD
```

Network allowlist via iptables di dalam GitHub Actions runner (atau via resolver DNS allowlist): `api.github.com`, `api.anthropic.com`, `registry.npmjs.org`, `pypi.org`, `files.pythonhosted.org`.

### 3.7 Credential redaction

Sebelum post comment ke GitHub, jalankan redactor regex:

```python
PATTERNS = [
    r"ghp_[A-Za-z0-9]{36,}",
    r"ghs_[A-Za-z0-9]{36,}",
    r"sk-ant-[A-Za-z0-9\-_]{20,}",
    r"AKIA[0-9A-Z]{16}",
    r"(?i)(password|secret|api[_-]?key)\s*[:=]\s*[\"']?[A-Za-z0-9+/=_\-]{8,}",
]
```

Fail-closed: kalau match ditemukan, comment dibatalkan dan alert dikirim.

### 3.8 State store (Postgres)

Skema inti:

```sql
CREATE TABLE installations (
  id BIGINT PRIMARY KEY,
  account_login TEXT NOT NULL,
  created_at TIMESTAMPTZ DEFAULT now()
);

CREATE TABLE pull_requests (
  id BIGSERIAL PRIMARY KEY,
  repo_full_name TEXT NOT NULL,
  pr_number INT NOT NULL,
  head_sha TEXT NOT NULL,
  last_reviewed_sha TEXT,
  status TEXT,  -- pending|reviewing|reviewed|error
  UNIQUE (repo_full_name, pr_number)
);

CREATE TABLE review_threads (
  id BIGSERIAL PRIMARY KEY,
  pr_id BIGINT REFERENCES pull_requests(id),
  path TEXT,
  anchor_line INT,
  anchor_sha TEXT,
  body_hash TEXT,  -- untuk dedupe
  severity TEXT,
  gh_review_comment_id BIGINT,
  resolved_at TIMESTAMPTZ
);

CREATE TABLE review_runs (
  id BIGSERIAL PRIMARY KEY,
  pr_id BIGINT REFERENCES pull_requests(id),
  head_sha TEXT,
  started_at TIMESTAMPTZ,
  finished_at TIMESTAMPTZ,
  tokens_in INT,
  tokens_out INT,
  cost_usd NUMERIC(10,4),
  model TEXT,
  status TEXT,
  error TEXT
);

CREATE TABLE agent_mentions (
  id BIGSERIAL PRIMARY KEY,
  pr_id BIGINT REFERENCES pull_requests(id),
  comment_id BIGINT,
  intent TEXT,
  model TEXT,
  cost_usd NUMERIC(10,4),
  created_at TIMESTAMPTZ DEFAULT now()
);
```

### 3.9 Incremental review mekanisme

Pada `pull_request.synchronize`:

1. Load `last_reviewed_sha` dari DB.
2. Jika ada: `diff = git diff last_reviewed_sha head_sha` → agent hanya review rentang itu (tapi boleh pakai konteks di luar range untuk eksplorasi).
3. Jika tidak ada (force-push terdeteksi via `before_sha` hilang dari history): fallback full review, tapi bandingkan hash body finding lama ke finding baru untuk dedupe.
4. Threads lama: iterate → untuk tiap thread, cek apakah `anchor_line` masih ada dan masih menunjukkan masalah serupa. Kalau tidak, mark resolved via GraphQL:

```graphql
mutation { minimizeComment(input: {subjectId: $id, classifier: RESOLVED}) { ... } }
```

---

## 4. Model routing

| Trigger | Model | Alasan |
|---|---|---|
| Classify `@agent` mention | Claude Haiku 4.5 | sub-second, <$0.001 |
| Jawab pertanyaan simple | Claude Haiku 4.5 | cukup untuk Q&A faktual |
| Review draft + self-critique | Claude Sonnet 4.6 | kualitas tinggi, harga 5x lebih murah dari Opus |
| Path kritis (auth, billing, crypto, migration SQL) | Claude Opus 4.6 | lebih teliti, worth biaya di area risk tinggi |
| Formatting JSON akhir | Sonnet 4.6 | structured output reliable |

Escalation rule: jika file yang disentuh cocok dengan pattern di `.github/agent.yml` (mis. `auth/**`, `migrations/**`) → auto-upgrade ke Opus untuk draft pass.

---

## 5. Phases (roadmap eksekusi)

| Phase | Scope | Estimasi |
|---|---|---|
| 0 — Setup | GitHub App terbuat, VPS ready, repo skeleton (FastAPI + LangGraph + Alembic), CI GitHub Actions base | 1–2 hari |
| 1 — MVP Review | Auto-review pada PR open/synchronize, single-model Sonnet, no incremental, post summary + inline | 4–6 hari |
| 2 — Conversational | `@agent` handler, Haiku classifier, inline Q&A | 2–3 hari |
| 3 — Incremental + resolve | State store, thread tracking, auto-resolve fixed threads, force-push aware | 4–5 hari |
| 4 — Sandbox & hardening | Pindah eksekusi ke Actions, bwrap sandbox, network allowlist, credential redaction, retry/DLQ | 4–5 hari |
| 5 — Polish | Per-repo `.github/agent.yml` config, cost dashboard, prompt iteration berbasis feedback | ongoing |

Total sampai "siap pakai di tim sendiri": ~3 minggu kerja fokus.

---

## 6. Struktur repo yang disarankan

```
review-agent/
├── services/
│   ├── webhook/              # FastAPI receiver
│   ├── worker/               # (opsional kalau tidak full-Actions) RQ worker
│   └── review_agent/         # LangGraph agent, jalan di Actions
│       ├── graph.py
│       ├── nodes/
│       │   ├── load.py
│       │   ├── explore.py
│       │   ├── draft.py
│       │   ├── critique.py
│       │   └── post.py
│       ├── tools/
│       │   ├── code_search.py
│       │   ├── file_read.py
│       │   └── gh.py
│       ├── prompts/
│       │   ├── draft.md
│       │   ├── critique.md
│       │   └── classifier.md
│       └── sandbox.py        # bwrap wrappers
├── packages/
│   ├── gh_client/            # shared GitHub API client
│   ├── redactor/             # credential redaction
│   └── state/                # SQLAlchemy models + repositories
├── infra/
│   ├── docker-compose.yml    # VPS stack
│   ├── Caddyfile
│   └── migrations/           # Alembic
├── .github/
│   └── workflows/
│       └── review.yml        # reusable workflow: dispatched per PR
├── tests/
├── pyproject.toml
└── README.md
```

---

## 7. Prompt strategy (kunci signal/noise)

Learning paling penting dari artikel Upsun: "making reviews consistently useful is the hard problem". Starter rules yang saya rekomendasikan di system prompt `draft.md`:

1. **Only flag what matters.** Skip style nits kalau repo punya linter/formatter. Asumsikan CI sudah menangkap syntax error, missing imports, type errors.
2. **Confidence threshold.** Setiap finding wajib disertai `confidence: 0..1`. Drop <0.7.
3. **Tie to evidence.** Finding harus refer ke file:line konkret + (opsional) kutipan code. Tolak claim yang tidak bisa di-trace.
4. **Cross-check with linked issue.** Kalau PR body bilang "Closes #123", bandingkan scope PR dengan issue description. Flag mismatch.
5. **Respect existing patterns.** Sebelum bilang "kode ini salah", cek ada berapa tempat lain di repo yang pakai pola sama. Kalau >3, probably konvensi tim.
6. **No redundant reviews.** Kalau `resolve_fixed` node menemukan thread lama yang sudah diperbaiki, praise ringkas lebih baik daripada silence.
7. **Avoid "LGTM but..." spam.** Kalau tidak ada substantive finding, summary saja, jangan karang.

---

## 8. Observability & cost control

- **Structured logging** (`structlog`) per review run, shipped ke file atau Loki.
- **Cost ledger**: setiap Claude API call tulis ke `review_runs.cost_usd`. Query agregat per repo per minggu.
- **Circuit breaker**: per repo, max 20 reviews/jam. Exceed → skip dengan comment "rate-limited".
- **Kill switch**: env var `AGENT_ENABLED=false` → webhook receiver tetap ack 200 tapi skip semua dispatch.
- **Metrics endpoint**: `/metrics` Prometheus-compatible (`review_duration_seconds`, `findings_total{severity}`, `tokens_total{model}`).

---

## 9. Estimasi cost operasional (asumsi 200 PR/bulan, 2 review/PR)

| Item | Biaya/bulan |
|---|---|
| VPS 4 GB RAM, 2 vCPU (Hetzner CX22 / DO) | ~$6–10 |
| Claude Sonnet review: 400 reviews × ~$0.15 | ~$60 |
| Claude Haiku classifier + Q&A: ~500 calls × ~$0.002 | ~$1 |
| GitHub Actions (private repo, ~3 menit/review × 400) | ~$10 (atau gratis di public repo) |
| Domain + TLS (Caddy) | $1 |
| **Total** | **~$75–85/bulan** |

Per-PR: ~$0.40 — sedikit di bawah angka Upsun ($1/MR) karena pakai Sonnet default, bukan Opus.

---

## 10. Risiko & mitigasi

| Risiko | Mitigasi |
|---|---|
| Webhook → Actions latency 30–60s | Acceptable untuk async review; post "Review starting..." comment awal agar user tahu. |
| LangGraph versi muda, breaking change | Pin version di `pyproject.toml`, follow changelog; fallback ke plain ReAct loop kalau perlu. |
| Hallucinated findings (contoh Upsun: "Go 1.25 doesn't exist") | Self-critique pass + confidence threshold + tool-verify claims saat ragu. |
| Credential leak di comment | Redactor fail-closed. Test suite dengan fixture token palsu. |
| Runaway cost (loop tak terbatas) | Hard cap per-review: max 15 tool calls, max 50k input tokens; kill setelah 5 menit walltime. |
| PR sangat besar (>500 files) | Skip + comment "PR too large for auto-review, please request manually". |
| Force-push menghapus history | Detect via absent `before_sha`; fallback ke full review, tandai di DB. |

---

## 11. Keputusan yang masih bisa di-defer

- **Per-repo config** (`.github/agent.yml` untuk rules & severity threshold) — fitur fase 5.
- **Suggestion apply flow** (one-click suggestions GitHub mendukung via ``` ```suggestion ``` ``` block) — tambahkan di fase 1 kalau mudah, baik untuk UX.
- **Cost dashboard UI** — fase 5, bisa start dengan query SQL manual.
- **Multi-repo config sharing** — phase 6+.
- **Linear/Jira integration** — tidak termasuk scope sekarang (user pilih GitHub Issues only). Siapkan interface `IssueProvider` agar mudah ditambah nanti.

---

## 12. Langkah pertama konkret

1. Register GitHub App (dev instance, install di 1 repo coba).
2. Setup VPS: Ubuntu 24.04 + Docker + Caddy + Postgres.
3. Bootstrap repo Python: `pyproject.toml`, `fastapi`, `langgraph`, `langchain-anthropic`, `pygithub`, `alembic`, `sqlalchemy`.
4. Tulis webhook verifier + event handler shell.
5. Implementasi node `load_pr_context` + `draft_review` minimal — bisa post review dummy ke PR test.
6. Iterate dari situ mengikuti phase di §5.

---

Kalau mau, saya bisa langsung mulai scaffold repo-nya (Phase 0) di folder ini, atau fokus ke salah satu bagian dulu seperti design prompt untuk `draft.md` atau implementasi LangGraph graph-nya.
