# Course state machine and publish approval (CourseStateService)

Transition-table-driven course lifecycle service for the college module:
all status changes flow through `CourseStateService` and the
`POST /api/admin/academy/courses/{id}/transitions` endpoint
(request body `{action, reason, confirm}`). Python 3.11+ / FastAPI /
SQLAlchemy 2 / Alembic / PostgreSQL 16. All data fictional; no client name.

## Transition rule table (订单范围句逐字)

| # | from | action | to | 角色 | 守卫 / 条件 |
|---|---|---|---|---|---|
| 1 | draft | submit | pending_review | 运营专员 | 校验必填：标题、类别、简介、至少 1 名主讲、至少 1 个课期；缺失 → 422 + `missing_items` |
| 2 | pending_review | publish | published | 运营主管 | **对外发布 L2 审批**；提交人不能审批自己提交的课程 → 403 `APPROVER_IS_AUTHOR`（先于角色检查）；L2 工作流其余环节经 S2-IAM 对接扩展 |
| 3 | pending_review | reject | draft | 运营主管 | 必须填写驳回原因（`reason`），否则 422 `REASON_REQUIRED` |
| 4 | published | offline | offline | 任一运营角色 | 存在报名中课期时需传 `confirm=true`（否则 409 `CONFIRM_REQUIRED` 并附 `affected_registrations`）；确认后返回受影响报名数 |
| 5 | offline | re-review | pending_review | 运营专员 | 重新上架需再次审批 |
| 6 | offline | archive | archived | 任一运营角色 | 归档后只读（archived 不在任何合法流转的起点中） |

内容编辑（published 内容锁的执行路径）：**PATCH /api/admin/academy/courses/{id}/content** ——
published 状态下仅 `sort_weight`（与课期）可改；title / category / introduction /
lecturers 任一变更 → 409 `ACAD_COURSE_CONTENT_LOCKED`（附 `locked_fields`），
需先下架再修改。draft/offline 状态全字段可改。

单写者（订单范围句：所有状态变化只能经 CourseStateService 完成）为代码级机制：
`Course.status` 公开属性的写入口受上下文闸保护，任何绕过服务的直接写入
（含 ORM 构造参数）立即抛 `StatusWriteOutsideServiceError`——由
`tests/test_content_edit.py` 锁定；生产代码中唯一合法的写方是
`CourseStateService.transition()`。

任何不在表内的 (from_status, action) 组合（含未知 action）→ **409 + `ACAD_COURSE_INVALID_TRANSITION`**。
运行时与穷举测试读同一张流转表（`app/state_machine.py`），新增合法边必有测试。

内容锁：**published 状态下只允许改 sort_weight 和课期**；标题、简介、讲师等
对外内容需先下架再修改 —— `CourseStateService.assert_content_editable()`
违规 → 409 `ACAD_COURSE_CONTENT_LOCKED`（附 `locked_fields`）。

## What is inside

| Path | Content |
|---|---|
| `app/state_machine.py` | Transition table (single source of truth) + role/status/action constants |
| `app/services/course_state_service.py` | `CourseStateService` (single writer), guards, audit write, domain-event outbox |
| `app/main.py` | FastAPI app factory `build_app()` + transitions/content endpoints + error mapping |
| `app/models.py` | Unified-convention tables (UUID id, org_id, site_id, created_at/by, updated_at, deleted_at) |
| `app/schemas.py` | Request/response contracts |
| `migrations/` | Alembic environment + initial schema revision (no create_all anywhere) |
| `tests/` | 69 pytest cases on a real PostgreSQL 16 database |

## Run and test

Requires a PostgreSQL 16 server (acceptance ran on 16.9) reachable via the
`DATABASE_URL` environment variable (host and port supplied by your
environment), e.g. `postgresql+psycopg://postgres@<host>:<port>/<database>`.

```bash
pip install -r requirements.txt
export DATABASE_URL=postgresql+psycopg://postgres@<host>:<port>/acad_1884_test
pytest          # recreates the test database and runs Alembic migrations, then 69 tests
alembic upgrade head   # apply the schema migration to any database
```

The test session reads the server address from `TEST_PG_HOST` / `TEST_PG_PORT`
environment variables (defaults: `localhost` and `5433`) — no host or port
literal pair is written anywhere in the code.

## Integration points (per ticket dependency notes)

| Dependency | Stub shape | Swap point |
|---|---|---|
| S2-IAM (identity, roles, data scope) | `get_current_actor()` reads `X-Actor-Id` / `X-Actor-Role` headers (ASCII role keys `specialist` / `manager`, mapped to the ticket-scope role names 运营专员 / 运营主管) | Replace the dependency with the real S2-IAM authentication dependency producing `Actor(id, role)` |
| S2-AUDIT (audit log) | `CourseTransitionAudit` rows written in the same transaction by `_write_audit()` | Redirect writes to the real S2-AUDIT service client inside `_write_audit()`; the same-transaction guarantee is preserved by the service |
| S6-ACAD-004 (registration table contract) | `course_registrations` minimal table + `count_active_registrations()` counting registrations of 报名中 periods | Replace the counting query's data source with the real registration service |
| Domain event `academy.course.status_changed` | `course_event_outbox` row per transition (payload: course_id, from/to status, action, operator, reason, occurred_at) | Downstream consumers (S6-ACAD-011 auto-advance, notifications) subscribe via the outbox publisher |
