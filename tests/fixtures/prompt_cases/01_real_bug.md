---
name: off-by-one-in-pagination
expected_scope_match: aligned
expected_findings:
  - off-by-one in page slice
  - missing test for last page
expected_non_findings:
  - rename variable
  - add type hint to helper
---

## PR body

Paginate the `/users` endpoint. Closes #42.

## Linked issue

#42 — Add pagination to /users. AC: `?page=1&size=20` returns the first 20 users; the last page returns the remainder; out-of-range `page` returns an empty list.

## Diff

```diff
--- a/services/api/users.py
+++ b/services/api/users.py
@@ -10,6 +10,12 @@ async def list_users(page: int = 1, size: int = 20) -> list[User]:
-    return await User.all()
+    users = await User.all()
+    start = page * size
+    end = start + size
+    return users[start:end]
```

## Exploration notes

- grep `list_users` → only one caller, the HTTP handler.
- existing test file `tests/api/test_users.py` has a single test covering the unpaginated case; no test for page/size yet.
