# Verification — CourseStateService (course state machine and publish approval)

## Environment

- Windows 10 (10.0.19045); Python 3.13.14; pytest 9.2.0
- PostgreSQL **16.9** (compiled by Visual C++ build 1943, 64-bit) — acceptance
  ran on a real PostgreSQL 16 server addressed through the `DATABASE_URL` /
  `TEST_PG_HOST` / `TEST_PG_PORT` environment variables; the test database was
  recreated from scratch and schema applied via **Alembic migration 0001** (no
  create_all in the codebase)
- Installed dependency versions (pip, 2026-11-28): fastapi 0.165.0,
  sqlalchemy 2.1.8, alembic 1.20.1, psycopg 3.3.9 (psycopg[binary]),
  pydantic 2.14.4, httpx 0.28.1, pytest 9.2.0

## Test run (real commands and raw output)

(rootdir 行含本机文件系统路径，按订单数据保密条款隐去；其余为终端原样誊抄)

```text
$ pytest
platform win32 -- Python 3.13.14, pytest-9.2.0, pluggy-1.7.0
plugins: anyio-4.16.0, platformdirs-4.14.5, asyncio-1.5.0
collected 69 items

tests\test_audit.py ...                                                  [  4%]
tests\test_author_gate.py ....                                           [ 10%]
tests\test_content_edit.py ..........                                    [ 24%]
tests\test_domain_event.py ..                                            [ 27%]
tests\test_illegal_transitions.py ..........................             [ 65%]
tests\test_legal_transitions.py ........                                 [ 76%]
tests\test_offline_confirm.py ....                                       [ 82%]
tests\test_published_edit_lock.py .....                                  [ 89%]
tests\test_submit_validation.py .......                                  [100%]

============================= 69 passed in 34.31s =============================
```

## Acceptance criteria mapping (AC quoted verbatim)

AC-1: "Each of the 6 legal transfers passed the test case; any illegal transfer returned 409 and ACAD_COURSE_INVALID_TRANSITION"
- Legal side: `tests/test_legal_transitions.py` drives all 6 edges end to end —
  draft→pending_review (submit), pending_review→published (publish),
  pending_review→draft (reject with reason), published→offline (offline),
  offline→pending_review (re-review), offline→archived (archive); plus
  archived read-only and unknown-action cases.
- Illegal side: `tests/test_illegal_transitions.py` enumerates **every**
  (from_status, action) pair NOT in the transition table
  (5 statuses × 6 actions − 6 legal = 24 pairs, plus a counting guardrail
  asserting the table has exactly 6 rows) and asserts 409 +
  `ACAD_COURSE_INVALID_TRANSITION` with the exact from_status/action echoed;
  runtime and tests read the same `TRANSITIONS` table.

AC-2: "The author returned 403 when approving the course he submitted (test passed)"
- `tests/test_author_gate.py`: the submitting 运营专员 calling publish →
  403 `APPROVER_IS_AUTHOR`; a course whose submitted_by is the 运营主管
  himself, approved by that same manager → still 403
  `APPROVER_IS_AUTHOR` (author exclusion fires before the role check);
  a non-author 运营主管 approves → 200 published (control path);
  a non-author 运营专员 calling publish → 403 `ROLE_FORBIDDEN`.

AC-3: "Each transfer has a record with the status before and after in the audit log (test assertion)"
- `tests/test_audit.py`: a 4-transition lifecycle produces 4 audit rows, each
  asserted field by field (operator_id, operator_role, action, from_status,
  to_status, reason, created_at); a 409 illegal attempt and a 403 author
  attempt write NO audit row (and no event row).

AC-4: "Submission for review fails when there is no lecturer or course schedule, and a list of missing items is returned"
- `tests/test_submit_validation.py`: courses seeded missing exactly one
  requirement at a time — the 422 `missing_items` list names precisely that
  one (lecturer / course_period / title / category / introduction); a course
  missing everything returns all five items in a fixed order; a complete
  course submits with 200.

## Ticket-scope rules covered beyond the ACs

- offline confirm gate: `tests/test_offline_confirm.py` — offline with
  报名中 periods without confirm → 409 `CONFIRM_REQUIRED` carrying
  `affected_registrations`; with `confirm=true` → 200 and the response body
  returns the affected count (2 and 3 cases seeded); confirm=false rejected
  like the default; no enrolling registrations → no confirm needed.
- published content lock with a real execution path:
  `PATCH /api/admin/academy/courses/{id}/content` +
  `tests/test_content_edit.py` — published blocks title/introduction/
  lecturers changes (409 `ACAD_COURSE_CONTENT_LOCKED` with `locked_fields`),
  allows sort_weight (value asserted updated in DB); draft allows all fields;
  offline unlocks external content (先下架再修改) then re-review resubmits.
- single writer (所有状态变化只能经 CourseStateService 完成):
  `Course.status` is a property guarded by a context-var gate — direct writes
  from outside the service (attribute or constructor kwarg) raise
  `StatusWriteOutsideServiceError` (tests/test_content_edit.py); the control
  path shows the service writing via the transitions endpoint succeeds.
- domain event: `tests/test_domain_event.py` — one `academy.course.status_changed`
  outbox row per successful transition, payload asserted field by field
  (course_id, from/to status, action, operator id/role, reason, occurred_at);
  reject reason lands in the payload.
- soft-delete compliance: submit-completeness counting and registration
  counting filter `deleted_at IS NULL` (soft-deleted lecturers/periods/
  registrations are not counted).

## Mutation self-checks (variant experiments run before submission)

- Removing the author-exclusion guard → 2 author-gate tests fail; restored →
  all green (proves the guard is what the tests assert, not coincidence).
- Removing the offline confirm gate → 2 confirm tests fail; restored → all
  green.
- The single-writer gate is itself tested by construction: both bypass paths
  (attribute write and constructor kwarg) are asserted to raise.

## Known caveats (documented, not defects)

- HTTP headers carry an ASCII role key (`specialist`/`manager`); the mapping to
  the ticket-scope role names 运营专员/运营主管 happens in the S2-IAM stub
  (`get_current_actor`). HTTP headers cannot carry non-ASCII values.
- The audit/event writes go to local tables through the S2-AUDIT interface
  stub; the real service client swap point is documented in the README.
