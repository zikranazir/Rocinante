"""Unit tests for the prompts package.

These cover the loader contract and the `ReviewDraft` schema. They do NOT hit
the Anthropic API — that's the integration test added in P1-8 onward.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from services.review_agent.prompts import (
    Category,
    Finding,
    ReviewDraft,
    ScopeMatch,
    Severity,
    load_prompt,
)


def test_load_draft_returns_system_and_user_template() -> None:
    system, _user_template = load_prompt("draft")

    assert "Only flag what matters" in system
    assert "ReviewDraft" in system
    assert system.startswith("You are a code reviewer")


def test_user_template_substitutes_all_fields() -> None:
    _, user_template = load_prompt("draft")

    rendered = user_template.substitute(
        repo_full_name="acme/widgets",
        pr_number="42",
        pr_title="Add pagination",
        head_sha="deadbeef",
        base_ref="main",
        head_ref="feat/pagination",
        pr_body="Closes #17",
        linked_issue="Issue #17 body",
        diff="--- a/x\n+++ b/x\n@@ -1 +1 @@\n-a\n+b\n",
        existing_threads="none",
        exploration_notes="no tool calls yet",
    )
    assert "acme/widgets" in rendered
    assert "#42" in rendered
    assert "feat/pagination" in rendered
    # No unsubstituted placeholders left behind.
    assert "{{" not in rendered
    assert "${" not in rendered


def test_user_template_missing_field_raises() -> None:
    _, user_template = load_prompt("draft")
    with pytest.raises(KeyError):
        user_template.substitute(repo_full_name="acme/widgets")


def test_load_prompt_unknown_name_raises() -> None:
    with pytest.raises(FileNotFoundError):
        load_prompt("does-not-exist")


def test_review_draft_roundtrips_minimal_payload() -> None:
    payload = {
        "summary": "Looks fine; one scope concern.",
        "scope_match": "partial",
        "findings": [],
    }
    draft = ReviewDraft.model_validate(payload)
    assert draft.scope_match is ScopeMatch.PARTIAL
    assert draft.findings == []


def test_review_draft_accepts_typical_finding() -> None:
    payload = {
        "summary": "One off-by-one.",
        "scope_match": "aligned",
        "findings": [
            {
                "category": "bug",
                "severity": "high",
                "confidence": 0.9,
                "file": "services/api/users.py",
                "line": 14,
                "title": "Off-by-one in pagination slice",
                "body": "`start = page * size` should be `(page - 1) * size` for 1-indexed pages.",
            }
        ],
    }
    draft = ReviewDraft.model_validate(payload)
    assert len(draft.findings) == 1
    assert draft.findings[0].category is Category.BUG
    assert draft.findings[0].severity is Severity.HIGH


def test_review_draft_rejects_confidence_over_one() -> None:
    with pytest.raises(ValidationError):
        Finding.model_validate(
            {
                "category": "bug",
                "severity": "low",
                "confidence": 1.5,
                "file": "a.py",
                "line": 1,
                "title": "t",
                "body": "b",
            }
        )


def test_review_draft_rejects_end_before_start() -> None:
    with pytest.raises(ValidationError):
        Finding.model_validate(
            {
                "category": "bug",
                "severity": "low",
                "confidence": 0.8,
                "file": "a.py",
                "line": 10,
                "start_line": 20,
                "end_line": 5,
                "title": "t",
                "body": "b",
            }
        )


def test_review_draft_rejects_extra_fields() -> None:
    with pytest.raises(ValidationError):
        ReviewDraft.model_validate(
            {
                "summary": "x",
                "scope_match": "aligned",
                "findings": [],
                "sneaky_extra": True,
            }
        )


def test_review_draft_serializes_to_json_roundtrip() -> None:
    draft = ReviewDraft(
        summary="OK",
        scope_match=ScopeMatch.ALIGNED,
        findings=[],
    )
    raw = draft.model_dump_json()
    assert ReviewDraft.model_validate_json(raw) == draft


def test_fixture_cases_exist_and_have_frontmatter() -> None:
    fixtures_dir = Path(__file__).parent.parent / "fixtures" / "prompt_cases"
    md_files = sorted(p for p in fixtures_dir.glob("*.md") if p.name != "README.md")
    assert len(md_files) >= 3, "expect at least 3 prompt fixture cases"
    for path in md_files:
        content = path.read_text(encoding="utf-8")
        assert content.startswith("---\n"), f"{path.name} missing frontmatter opener"
        assert "\n---\n" in content[4:], f"{path.name} missing frontmatter closer"
        assert "## Diff" in content, f"{path.name} missing diff section"


def test_review_draft_schema_is_stable() -> None:
    """If you change ReviewDraft, you're also changing the prompt contract. Fail loudly."""
    schema = ReviewDraft.model_json_schema()
    # Re-serialize so dict-order differences don't break the test.
    schema_str = json.dumps(schema, sort_keys=True)
    assert "summary" in schema_str
    assert "scope_match" in schema_str
    assert "findings" in schema_str
    # Extra fields should be forbidden both on ReviewDraft and on Finding.
    assert '"additionalProperties": false' in schema_str
