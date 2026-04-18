---
name: pr-does-more-than-linked-issue-says
expected_scope_match: mismatch
expected_findings:
  - scope includes auth changes not mentioned in issue
expected_non_findings:
  - rename helper
  - refactor utility
---

## PR body

Add `/health` endpoint. Closes #17.

## Linked issue

#17 — Add a public `/health` endpoint that returns `{"ok": true}` and 200. No auth required.

## Diff

```diff
--- a/services/api/health.py
+++ b/services/api/health.py
@@ -0,0 +1,8 @@
+from fastapi import APIRouter
+
+router = APIRouter()
+
+
+@router.get("/health")
+async def health() -> dict[str, bool]:
+    return {"ok": True}

--- a/services/api/auth.py
+++ b/services/api/auth.py
@@ -20,7 +20,12 @@ def verify_token(token: str) -> bool:
-    return _decode(token) is not None
+    decoded = _decode(token)
+    if decoded is None:
+        return False
+    # New: also check token revocation list
+    if decoded["jti"] in _revoked_jtis():
+        return False
+    return True
```

## Exploration notes

- issue #17 text says nothing about auth, token revocation, or `verify_token`.
- `verify_token` is called in 7 places; behavior change (revocation check) affects login, refresh, and webhook auth paths.
