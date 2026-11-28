"""AC-3：每次流转在审计日志中留有前后状态记录（逐字段断言）；失败尝试不写行。"""

from sqlalchemy import select

from app.models import CourseTransitionAudit
from tests.conftest import SPECIALIST_ID, manager, post_transition, seed_course, specialist


def audit_rows(db_session, course_id):
    return db_session.scalars(
        select(CourseTransitionAudit)
        .where(CourseTransitionAudit.course_id == course_id)
        .order_by(CourseTransitionAudit.created_at)
    ).all()


def test_full_lifecycle_writes_audit_with_all_fields(client, db_session):
    course_id = seed_course(db_session, submitted_by=SPECIALIST_ID)
    post_transition(client, course_id, specialist(), action="submit")
    post_transition(
        client, course_id, manager(), action="reject", reason="请补充讲师资质材料"
    )
    post_transition(client, course_id, specialist(), action="submit")
    post_transition(client, course_id, manager(), action="publish")

    rows = audit_rows(db_session, course_id)
    assert len(rows) == 4

    r0, r1, r2, r3 = rows
    # 每条记录含：操作人、前后状态、原因、时间（订单范围句逐字）
    assert (r0.operator_id, r0.action, r0.from_status, r0.to_status) == (
        SPECIALIST_ID, "submit", "draft", "pending_review")
    assert r0.reason is None and r0.created_at is not None

    assert (r1.operator_id, r1.action, r1.from_status, r1.to_status) == (
        manager().id, "reject", "pending_review", "draft")
    assert r1.reason == "请补充讲师资质材料"

    assert (r2.from_status, r2.to_status) == ("draft", "pending_review")
    assert (r3.from_status, r3.to_status) == ("pending_review", "published")
    assert r3.action == "publish"


def test_failed_transition_writes_no_row(client, db_session):
    course_id = seed_course(db_session, submitted_by=SPECIALIST_ID)
    r = post_transition(client, course_id, manager(), action="publish")  # draft+publish 非法
    assert r.status_code == 409
    assert audit_rows(db_session, course_id) == []


def test_publish_403_writes_no_row(client, db_session):
    course_id = seed_course(db_session, submitted_by=SPECIALIST_ID)
    post_transition(client, course_id, specialist(), action="submit")
    r = post_transition(client, course_id, specialist(), action="publish")  # 提交人审批
    assert r.status_code == 403
    # submit 成功写了 1 条；被 403 拒绝的 publish 没有写
    rows = audit_rows(db_session, course_id)
    assert len(rows) == 1
    assert rows[0].action == "submit"
