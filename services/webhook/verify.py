"""HMAC verification for GitHub webhook deliveries.

GitHub signs each webhook payload with `HMAC-SHA256(secret, body)` and sends
the digest as the `X-Hub-Signature-256: sha256=<hex>` header. This module
provides:

* `verify_signature` — pure helper, no I/O, timing-safe comparison.
* `WebhookVerifier` — FastAPI dependency factory. Raises at *construction*
  if the secret is empty (fail-closed per PLAN.md), returns 400 for missing
  header, 401 for a bad signature, and hands the raw body through on success
  so downstream handlers can re-parse without reading the stream twice.

The route itself and the secret wiring land in P1-2.
"""

from __future__ import annotations

import hmac
from hashlib import sha256
from typing import Final

from fastapi import HTTPException, Request, status

_SIG_PREFIX: Final[str] = "sha256="
_SIG_HEADER_NAME: Final[str] = "X-Hub-Signature-256"


def verify_signature(body: bytes, sig_header: str | None, secret: str) -> bool:
    """Return True iff `sig_header` is a valid HMAC-SHA256 for `body`.

    Returns False (not raises) for every failure mode — missing header,
    wrong prefix, wrong length, mismatched digest — so callers can decide
    between 400 (no header at all) and 401 (bad signature).
    """
    if not secret:
        # The dep factory catches this at startup; defend in depth here too.
        return False
    if not sig_header or not sig_header.startswith(_SIG_PREFIX):
        return False

    provided_hex = sig_header[len(_SIG_PREFIX) :]
    expected_hex = hmac.new(secret.encode("utf-8"), body, sha256).hexdigest()

    # compare_digest is length-insensitive and timing-safe; it still returns
    # False on length mismatch, which is what we want.
    return hmac.compare_digest(provided_hex, expected_hex)


class WebhookVerifier:
    """FastAPI dependency that verifies GitHub webhook signatures.

    Construct once at app startup with the resolved secret; install as a
    `Depends(...)` on the webhook route. The callable returns the raw
    request body so the route handler can parse it without re-reading the
    (already-consumed) stream.
    """

    def __init__(self, secret: str) -> None:
        if not secret:
            # Fail-closed: a misconfigured secret must stop the process, not
            # silently accept unverified payloads.
            raise RuntimeError(
                "WebhookVerifier requires a non-empty secret; refusing to start."
            )
        self._secret = secret

    async def __call__(self, request: Request) -> bytes:
        body = await request.body()
        sig_header = request.headers.get(_SIG_HEADER_NAME)
        if sig_header is None:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"missing {_SIG_HEADER_NAME} header",
            )
        if not verify_signature(body, sig_header, self._secret):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="invalid webhook signature",
            )
        return body


__all__ = ["WebhookVerifier", "verify_signature"]
