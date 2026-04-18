# Prompt fixture cases

Each `*.md` file in this directory describes one representative PR scenario used to eyeball prompt quality.

Layout per fixture:

```
---
name: short-slug
expected_scope_match: aligned | partial | mismatch | not_applicable
expected_findings: list of short keywords we'd want the agent to flag
expected_non_findings: list of things it MUST NOT flag (style, convention, etc.)
---

## PR body
<the body that would be passed to {{pr_body}}>

## Linked issue
<or "none">

## Diff
```diff
...
```

## Exploration notes
<what the tools would have returned>
```

These fixtures feed into:

- Manual eyeball review (a human reads the prompt + fixture + model output and judges "useful?").
- A future `tests/integration/test_prompt_golden.py` (P1-8-onward) that runs fixtures against Sonnet and asserts on structure + expected non-findings.

We start with three fixtures covering the three common shapes: a real bug, a stylistic nit (model must stay silent), and a scope mismatch.
