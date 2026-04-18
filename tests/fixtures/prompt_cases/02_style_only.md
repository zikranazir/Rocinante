---
name: style-only-change-should-stay-silent
expected_scope_match: not_applicable
expected_findings: []
expected_non_findings:
  - missing docstring
  - variable naming
  - import order
  - trailing whitespace
---

## PR body

Rename `tmp` to `buffer` and sort imports. No behavior change.

## Linked issue

none

## Diff

```diff
--- a/packages/io/reader.py
+++ b/packages/io/reader.py
@@ -1,6 +1,6 @@
-import os
 import sys
+import os

 def read(path):
-    tmp = open(path).read()
-    return tmp
+    buffer = open(path).read()
+    return buffer
```

## Exploration notes

- linter CI config: ruff + mypy strict. Import order and naming are enforced there already.
- no logic changed.
