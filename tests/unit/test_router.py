"""Unit tests for the webhook event router.

Covers:
- handler resolution for the five routes we care about in Phase 1
- unknown (event, action) tuples resolve to None (no-op path)
- fixture dispatch: pr_opened → on_pr_opened, issue_comment → on_issue_comment
- dispatcher swallows handler exceptions (never reraises to webhook caller)
- `/webhook` route returns 202 with HMAC-valid requests, and does so
  quickly (fire-and-forget, not awaiting the handler)
"""

from __future__ import annotations

import asyncio
import hmac
import json
import time
from hashlib import sha256
from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from services.webhook import router as router_mod
from services.webhook.router import (
    build_webhook_router,
    dispatch,
    on_pr_opened,
    resolve_handler,
)
from services.webhook.verify import WebhookVerifier

_SECRET = "correct-horse-battery-staple"
_FIXTURES = Path(__file__).parent.parent / "fixtures" / "webhook"


def _load_fixture(name: str) -> dict[str, Any]:
    return json.loads((_FIXTURES / name).read_text(encoding="utf-8"))


def _sign(body: bytes) -> str:
    return "sha256=" + hmac.new(_SECRET.encode("utf-8"), body, sha256).hexdigest()


def _build_app() -> FastAPI:
    app = FastAPI()
    verifier = WebhookVerifier(_SECRET)
    app.include_router(build_webhook_router(verifier))
    return app


def test_resolve_handler_known_routes() -> None:
    assert resolve_handler("pull_request", "opened") is on_pr_opened
    assert resolve_handler("pull_request", "reopened") is on_pr_opened
    assert resolve_handler("pull_request", "synchronize") is router_mod.on_pr_synchronize
    assert resolve_handler("issue_comment", "created") is router_mod.on_issue_comment
    assert (
        resolve_handler("pull_request_review_comment", "created")
        is router_mod.on_pr_review_comment
    )


def test_resolve_handler_unknown_returns_none() -> None:
    assert resolve_handler("pull_request", "closed") is None
    assert resolve_handler("ping", None) is None
    assert resolve_handler("star", "created") is None


async def test_dispatch_invokes_correct_handler_for_pr_opened(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[tuple[str, dict[str, Any]]] = []

    async def fake(payload: dict[str, Any], correlation_id: str) -> None:
        calls.append((correlation_id, payload))

    monkeypatch.setitem(router_mod._ROUTES, ("pull_request", "opened"), fake)

    payload = _load_fixture("pr_opened.json")
    ran = await dispatch("pull_request", payload, correlation_id="cid-1")

    assert ran is True
    assert len(calls) == 1
    assert calls[0][0] == "cid-1"
    assert calls[0][1]["pull_request"]["number"] == 42


async def test_dispatch_invokes_correct_handler_for_issue_comment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[str] = []

    async def fake(payload: dict[str, Any], correlation_id: str) -> None:
        calls.append(correlation_id)

    monkeypatch.setitem(router_mod._ROUTES, ("issue_comment", "created"), fake)

    payload = _load_fixture("issue_comment_created.json")
    ran = await dispatch("issue_comment", payload, correlation_id="cid-2")

    assert ran is True
    assert calls == ["cid-2"]


async def test_dispatch_unknown_event_is_noop() -> None:
    ran = await dispatch("star", {"action": "created"}, correlation_id="cid-3")
    assert ran is False


async def test_dispatch_swallows_handler_exception(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def boom(payload: dict[str, Any], correlation_id: str) -> None:
        raise RuntimeError("handler crashed")

    monkeypatch.setitem(router_mod._ROUTES, ("pull_request", "opened"), boom)

    payload = _load_fixture("pr_opened.json")
    # Must not raise — webhook caller returned 202 already.
    ran = await dispatch("pull_request", payload, correlation_id="cid-4")
    assert ran is False


def test_webhook_returns_202_on_valid_signature(monkeypatch: pytest.MonkeyPatch) -> None:
    hit: list[str] = []

    async def fake(payload: dict[str, Any], correlation_id: str) -> None:
        hit.append(correlation_id)

    monkeypatch.setitem(router_mod._ROUTES, ("pull_request", "opened"), fake)

    app = _build_app()
    client = TestClient(app)
    body = json.dumps(_load_fixture("pr_opened.json")).encode()
    r = client.post(
        "/webhook",
        content=body,
        headers={
            "X-Hub-Signature-256": _sign(body),
            "X-GitHub-Event": "pull_request",
            "X-GitHub-Delivery": "abcd-1234",
            "Content-Type": "application/json",
        },
    )
    assert r.status_code == 202
    assert r.json()["accepted"] is True
    assert r.json()["correlation_id"] == "abcd-1234"


def test_webhook_rejects_missing_event_header() -> None:
    app = _build_app()
    client = TestClient(app)
    body = b'{"action":"opened"}'
    r = client.post(
        "/webhook",
        content=body,
        headers={
            "X-Hub-Signature-256": _sign(body),
            "Content-Type": "application/json",
        },
    )
    assert r.status_code == 400
    assert "X-GitHub-Event" in r.json()["detail"]


def test_webhook_rejects_non_json_body() -> None:
    app = _build_app()
    client = TestClient(app)
    body = b"not json"
    r = client.post(
        "/webhook",
        content=body,
        headers={
            "X-Hub-Signature-256": _sign(body),
            "X-GitHub-Event": "pull_request",
            "Content-Type": "application/json",
        },
    )
    assert r.status_code == 400


def test_webhook_ack_latency_is_fast(monkeypatch: pytest.MonkeyPatch) -> None:
    # PLAN.md caps /webhook at <1s. We prove the ack is decoupled from
    # handler runtime by having the handler sleep; the response must still
    # return promptly.
    async def slow(payload: dict[str, Any], correlation_id: str) -> None:
        await asyncio.sleep(2.0)  # handler intentionally slow

    monkeypatch.setitem(router_mod._ROUTES, ("pull_request", "opened"), slow)

    app = _build_app()
    client = TestClient(app)
    body = json.dumps(_load_fixture("pr_opened.json")).encode()

    t0 = time.perf_counter()
    r = client.post(
        "/webhook",
        content=body,
        headers={
            "X-Hub-Signature-256": _sign(body),
            "X-GitHub-Event": "pull_request",
            "Content-Type": "application/json",
        },
    )
    elapsed = time.perf_counter() - t0

    assert r.status_code == 202
    # Generous bound: the handler sleeps 2s, so anything under 1s proves the
    # dispatch is detached. Normal runs finish well under 100ms.
    assert elapsed < 1.0, f"webhook ack took {elapsed:.3f}s (expected <1s)"
