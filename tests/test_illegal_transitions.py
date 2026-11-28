"""AC-1 后半：非法流转穷举测试。

枚举与运行时读同一张流转表（ALL_STATUSES × ALL_ACTIONS 减去 TRANSITIONS），
保证「新增合法边必有测试、非法组合全部 409」。"""

import pytest

from app.state_machine import (
    ALL_ACTIONS,
    ALL_STATUSES,
    TRANSITIONS,
)
from tests.conftest import manager, post_transition, seed_course

ILLEGAL_PAIRS = [
    (s, a)
    for s in ALL_STATUSES
    for a in ALL_ACTIONS
    if (s, a) not in {(t.from_status, t.action) for t in TRANSITIONS}
]


def test_exhaustive_enumeration_is_24_pairs():
    """5 状态 × 6 动作 - 6 合法 = 24 个非法组合（计数护栏，防止表泄漏）。"""
    assert len(TRANSITIONS) == 6
    assert len(ILLEGAL_PAIRS) == 5 * 6 - 6


@pytest.mark.parametrize(("from_status", "action"), ILLEGAL_PAIRS)
def test_every_illegal_pair_returns_409_with_exact_code(client, db_session, from_status, action):
    """穷举：每个非法 (from_status, action) 组合都返回 409 + ACAD_COURSE_INVALID_TRANSITION。"""
    # 直接把课程状态置为目标 from_status（造数通道，聚焦流转表判定；
    # 生产代码写 status 必须经 CourseStateService，见单写者闸测试）
    course_id = seed_course(db_session, submitted_by=manager().id)
    from app.models import Course, CourseStatus
    from app.state_machine import status_write_context

    course = db_session.get(Course, course_id)
    with status_write_context():
        course.status = CourseStatus(from_status)
    db_session.commit()

    r = post_transition(client, course_id, manager(), action=action)
    assert r.status_code == 409, (from_status, action, r.text)
    detail = r.json()["detail"]
    assert detail["code"] == "ACAD_COURSE_INVALID_TRANSITION"
    assert detail["from_status"] == from_status
    assert detail["action"] == action


def test_illegal_attempt_writes_no_audit_row(client, db_session):
    from sqlalchemy import func, select

    from app.models import CourseTransitionAudit, CourseEventOutbox

    course_id = seed_course(db_session, submitted_by=manager().id)
    r = post_transition(client, course_id, manager(), action="publish")  # draft + publish 非法
    assert r.status_code == 409
    assert db_session.scalars(select(func.count()).select_from(CourseTransitionAudit)).one() == 0
    assert db_session.scalars(select(func.count()).select_from(CourseEventOutbox)).one() == 0
