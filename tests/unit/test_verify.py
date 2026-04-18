"""Unit tests for webhook HMAC verification.

Covers the three acceptance cases from P1-1 (valid / tampered / missing)
plus the fail-closed behaviors required by PLAN.md guardrails.
"""

from __future__ import annotations

import hmac
from hashlib import sha256

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from services.webhook.verify import WebhookVerifier, verify_signature

_SECRET = "correct-horse-battery-staple"


def _sign(body: bytes, secret: str = _SECRET) -> str:
    return "sha256=" + hmac.new(secret.encode("utf-8"), body, sha256).hexdigest()


def test_verify_signature_accepts_valid() -> None:
    body = b'{"action":"opened"}'
    assert verify_signature(body, _sign(body), _SECRET) is True


def test_verify_signature_rejects_tampered_body() -> None:
    original = b'{"action":"opened"}'
    sig = _sign(original)
    tampered = b'{"action":"closed"}'
    assert verify_signature(tampered, sig, _SECRET) is False


def test_verify_signature_rejects_missing_header() -> None:
    assert verify_signature(b"anything", None, _SECRET) is False


def test_verify_signature_rejects_wrong_prefix() -> None:
    body = b"x"
    sig = _sign(body).replace("sha256=", "sha1=", 1)
    assert verify_signature(body, sig, _SECRET) is False


def test_verify_signature_rejects_empty_secret() -> None:
    body = b"x"
    # Even if an attacker somehow produces a "signature" with the empty key,
    # verify_signature must refuse rather than compute HMAC("").
    assert verify_signature(body, _sign(body, ""), "") is False


def test_verifier_construction_rejects_empty_secret() -> None:
    with pytest.raises(RuntimeError, match="non-empty secret"):
        WebhookVerifier("")


def _make_test_app(secret: str = _SECRET) -> FastAPI:
    app = FastAPI()
    verifier = WebhookVerifier(secret)

    @app.post("/webhook")
    async def receive(body: bytes = __import__("fastapi").Depends(verifier)) -> dict[str, int]:
        return {"len": len(body)}

    return app


def test_dependency_returns_202_flow_on_valid_signature() -> None:
    # The endpoint above returns 200; the real /webhook route (P1-2) will
    # return 202. Here we just prove the dep lets the handler run on a valid
    # signature and hands through the raw body.
    app = _make_test_app()
    client = TestClient(app)
    body = b'{"zen":"Design for failure."}'
    r = client.post("/webhook", content=body, headers={"X-Hub-Signature-256": _sign(body)})
    assert r.status_code == 200
    assert r.json() == {"len": len(body)}


def test_dependency_returns_400_on_missing_header() -> None:
    app = _make_test_app()
    client = TestClient(app)
    r = client.post("/webhook", content=b"{}")
    assert r.status_code == 400
    assert "missing" in r.json()["detail"].lower()


def test_dependency_returns_401_on_bad_signature() -> None:
    app = _make_test_app()
    client = TestClient(app)
    r = client.post(
        "/webhook",
        content=b'{"a":1}',
        headers={"X-Hub-Signature-256": "sha256=" + "0" * 64},
    )
    assert r.status_code == 401
    assert r.json()["detail"] == "invalid webhook signature"


def test_dependency_direct_raises_http_exception_on_bad_sig() -> None:
    # Sanity: the __call__ path raises HTTPException rather than returning
    # None, so no request can "sneak through" with a falsy body.
    import asyncio

    verifier = WebhookVerifier(_SECRET)

    class _FakeReq:
        def __init__(self) -> None:
            self.headers: dict[str, str] = {"X-Hub-Signature-256": "sha256=deadbeef"}

        async def body(self) -> bytes:
            return b"hello"

    with pytest.raises(HTTPException) as exc:
        asyncio.run(verifier(_FakeReq()))  # type: ignore[arg-type]
    assert exc.value.status_code == 401
