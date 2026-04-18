"""Webhook event router.

The FastAPI `/webhook` route is thin by contract (PLAN.md — "ack in <1s"):
verify the HMAC, hand the body to `dispatch`, return 202. The heavy work
runs in a detached `asyncio.create_task` so the response isn't blocked.

Handlers here are stubs — they log with a correlation id and return. Real
work (clone, classify, dispatch to Actions, post comments) is wired in by
P1-5 / P1-7 / P1-8.
"""

from __future__ import annotations

import asyncio
import json
import uuid
from collections.abc import Awaitable, Callable
from typing import Any, Final

import structlog
from fastapi import APIRouter, HTTPException, Request, status
from fastapi.responses import JSONResponse

from .verify import WebhookVerifier

_log = structlog.get_logger(__name__)

# GitHub sends the event name in this header. Action (e.g. "opened") lives
# inside the JSON payload.
_EVENT_HEADER: Final[str] = "X-GitHub-Event"
_DELIVERY_HEADER: Final[str] = "X-GitHub-Delivery"

# Hold strong refs to detached tasks so the event loop can't GC them
# mid-flight. Tasks self-remove on completion.
_BACKGROUND_TASKS: set[asyncio.Task[bool]] = set()

Handler = Callable[[dict[str, Any], str], Awaitable[None]]


async def on_pr_opened(payload: dict[str, Any], correlation_id: str) -> None:
    pr = payload.get("pull_request", {})
    _log.info(
        "pr_opened",
        correlation_id=correlation_id,
        repo=payload.get("repository", {}).get("full_name"),
        pr_number=pr.get("number"),
        head_sha=pr.get("head", {}).get("sha"),
    )


async def on_pr_synchronize(payload: dict[str, Any], correlation_id: str) -> None:
    pr = payload.get("pull_request", {})
    _log.info(
        "pr_synchronize",
        correlation_id=correlation_id,
        repo=payload.get("repository", {}).get("full_name"),
        pr_number=pr.get("number"),
        head_sha=pr.get("head", {}).get("sha"),
    )


async def on_issue_comment(payload: dict[str, Any], correlation_id: str) -> None:
    _log.info(
        "issue_comment",
        correlation_id=correlation_id,
        repo=payload.get("repository", {}).get("full_name"),
        issue=payload.get("issue", {}).get("number"),
        comment_id=payload.get("comment", {}).get("id"),
    )


async def on_pr_review_comment(payload: dict[str, Any], correlation_id: str) -> None:
    _log.info(
        "pr_review_comment",
        correlation_id=correlation_id,
        repo=payload.get("repository", {}).get("full_name"),
        pr_number=payload.get("pull_request", {}).get("number"),
        comment_id=payload.get("comment", {}).get("id"),
    )


# (event_name, action) -> handler. A value of None for action means
# "any action for this event dispatches here".
_ROUTES: Final[dict[tuple[str, str | None], Handler]] = {
    ("pull_request", "opened"): on_pr_opened,
    ("pull_request", "reopened"): on_pr_opened,
    ("pull_request", "synchronize"): on_pr_synchronize,
    ("issue_comment", "created"): on_issue_comment,
    ("pull_request_review_comment", "created"): on_pr_review_comment,
}


def resolve_handler(event: str, action: str | None) -> Handler | None:
    """Return the handler for (event, action), or None if no route matches."""
    return _ROUTES.get((event, action))


async def dispatch(
    event: str,
    payload: dict[str, Any],
    correlation_id: str,
) -> bool:
    """Invoke the matching handler. Returns True if a handler ran.

    Caller is expected to have already scheduled this on a detached task.
    Any exception is logged and swallowed — a bad payload must not take down
    the webhook endpoint.
    """
    action = payload.get("action")
    handler = resolve_handler(event, action if isinstance(action, str) else None)
    # structlog reserves `event` as the positional log-message key; we pass
    # the GitHub event name under `gh_event` to avoid collision.
    if handler is None:
        _log.info(
            "webhook_event_ignored",
            correlation_id=correlation_id,
            gh_event=event,
            action=action,
        )
        return False
    try:
        await handler(payload, correlation_id)
    except Exception:
        # Deliberate blanket-except: log + swallow. The webhook caller has
        # already received 202; raising here would break unrelated retries.
        _log.exception(
            "webhook_handler_failed",
            correlation_id=correlation_id,
            gh_event=event,
            action=action,
        )
        return False
    return True


def build_webhook_router(verifier: WebhookVerifier) -> APIRouter:
    """Build the `/webhook` router bound to a configured verifier.

    The route verifies HMAC, parses JSON, schedules `dispatch` on a detached
    task, and returns 202 immediately. PLAN.md caps this path at <1s.
    """
    router = APIRouter()

    @router.post("/webhook", status_code=status.HTTP_202_ACCEPTED)
    async def webhook(request: Request) -> JSONResponse:
        # We call the verifier manually (rather than as a `Depends`) so we
        # can reuse the already-consumed body for JSON parsing below.
        body = await verifier(request)

        event = request.headers.get(_EVENT_HEADER)
        delivery_id = request.headers.get(_DELIVERY_HEADER)
        if event is None:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"missing {_EVENT_HEADER} header",
            )

        try:
            payload = json.loads(body)
        except json.JSONDecodeError as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="invalid JSON body",
            ) from exc
        if not isinstance(payload, dict):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="webhook body must be a JSON object",
            )

        correlation_id = delivery_id or uuid.uuid4().hex
        # Detached task: we do NOT await dispatch. `/webhook` returns 202
        # immediately; the handler runs concurrently. The ref is held in
        # _BACKGROUND_TASKS so the loop can't GC an in-flight task.
        task = asyncio.create_task(dispatch(event, payload, correlation_id))
        _BACKGROUND_TASKS.add(task)
        task.add_done_callback(_BACKGROUND_TASKS.discard)

        return JSONResponse(
            content={"accepted": True, "correlation_id": correlation_id},
            status_code=status.HTTP_202_ACCEPTED,
        )

    return router


__all__ = [
    "build_webhook_router",
    "dispatch",
    "on_issue_comment",
    "on_pr_opened",
    "on_pr_review_comment",
    "on_pr_synchronize",
    "resolve_handler",
]
