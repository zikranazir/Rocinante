"""Prompt templates and their pydantic output contracts.

The review pipeline (P1-8) loads `draft.md` via `load_prompt("draft")` and
parses the model response into `ReviewDraft`. Keeping the schema here — next
to the prompt — makes the wire contract a single source of truth.
"""

from __future__ import annotations

from enum import StrEnum
from pathlib import Path
from string import Template
from typing import Final

from pydantic import BaseModel, ConfigDict, Field, NonNegativeInt, field_validator

_PROMPTS_DIR: Final[Path] = Path(__file__).parent

_TEMPLATE_FIELDS: Final[frozenset[str]] = frozenset(
    {
        "repo_full_name",
        "pr_number",
        "pr_title",
        "head_sha",
        "base_ref",
        "head_ref",
        "pr_body",
        "linked_issue",
        "diff",
        "existing_threads",
        "exploration_notes",
    }
)


class Category(StrEnum):
    BUG = "bug"
    SECURITY = "security"
    PERF = "perf"
    SCOPE = "scope"
    API_BREAK = "api_break"
    CONCURRENCY = "concurrency"
    TEST_GAP = "test_gap"
    OTHER = "other"


class Severity(StrEnum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


class ScopeMatch(StrEnum):
    ALIGNED = "aligned"
    PARTIAL = "partial"
    MISMATCH = "mismatch"
    NOT_APPLICABLE = "not_applicable"


class Finding(BaseModel):
    model_config = ConfigDict(extra="forbid")

    category: Category
    severity: Severity
    confidence: float = Field(ge=0.0, le=1.0)
    file: str = Field(min_length=1)
    line: NonNegativeInt
    start_line: NonNegativeInt | None = None
    end_line: NonNegativeInt | None = None
    title: str = Field(min_length=1, max_length=120)
    body: str = Field(min_length=1)
    suggested_patch: str | None = None

    @field_validator("end_line")
    @classmethod
    def _end_not_before_start(
        cls, v: NonNegativeInt | None, info: object
    ) -> NonNegativeInt | None:
        # info is a ValidationInfo at runtime; typed as object to keep mypy happy
        # without importing pydantic internals.
        data = getattr(info, "data", None)
        start = data.get("start_line") if isinstance(data, dict) else None
        if v is not None and start is not None and v < start:
            raise ValueError("end_line must be >= start_line")
        return v


class ReviewDraft(BaseModel):
    model_config = ConfigDict(extra="forbid")

    summary: str = Field(min_length=1)
    scope_match: ScopeMatch
    findings: list[Finding] = Field(default_factory=list)


def _split_system_user(raw: str) -> tuple[str, str]:
    """Split a prompt file into system and user halves on the `# User` header.

    Prompt files start with `# System`, contain the system instructions, then
    `# User` marks the beginning of the user-message template.
    """
    marker = "\n# User"
    idx = raw.find(marker)
    if idx == -1:
        raise ValueError("prompt file missing '# User' section")
    system = raw[:idx]
    user_template = raw[idx + len(marker) :].lstrip("\n")
    # Strip the leading '# System' header — it's a document marker, not part
    # of the model input.
    system = system.replace("# System\n", "", 1).strip()
    return system, user_template


def load_prompt(name: str) -> tuple[str, Template]:
    """Load a prompt by name (without extension) and return (system, user_template).

    The user template is a `string.Template` using `$field` / `${field}` syntax
    — simple, whitespace-preserving, and non-executing.
    """
    path = _PROMPTS_DIR / f"{name}.md"
    raw = path.read_text(encoding="utf-8")
    # Strip HTML comment header so it doesn't ride along into the API call.
    if raw.startswith("<!--"):
        end = raw.find("-->")
        if end != -1:
            raw = raw[end + 3 :].lstrip()
    system, user_raw = _split_system_user(raw)
    # Convert `{{field}}` -> `${field}` so string.Template can substitute.
    user_raw_dollar = user_raw
    for field in _TEMPLATE_FIELDS:
        user_raw_dollar = user_raw_dollar.replace("{{" + field + "}}", "${" + field + "}")
    return system, Template(user_raw_dollar)


__all__ = [
    "Category",
    "Finding",
    "ReviewDraft",
    "ScopeMatch",
    "Severity",
    "load_prompt",
]
