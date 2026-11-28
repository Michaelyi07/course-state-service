"""published 状态内容锁（订单范围句逐字：published 状态下只允许改 sort_weight
和课期，标题、简介、讲师等对外内容需先下架再修改）。服务级机制 + 测试。"""

import pytest

from app.models import Course, CourseStatus
from app.services.course_state_service import ContentLockedError, CourseStateService
from tests.conftest import SPECIALIST_ID, seed_course


def _service(db_session):
    return CourseStateService(db_session)


def test_published_blocks_external_content_fields(db_session):
    course_id = seed_course(db_session, status=CourseStatus.published)
    course = db_session.get(Course, course_id)
    svc = _service(db_session)
    with pytest.raises(ContentLockedError) as exc:
        svc.assert_content_editable(course, ["title", "introduction", "lecturers"])
    assert exc.value.locked_fields == ["title", "introduction", "lecturers"]


def test_published_allows_sort_weight_and_periods(db_session):
    course_id = seed_course(db_session, status=CourseStatus.published)
    course = db_session.get(Course, course_id)
    _service(db_session).assert_content_editable(course, ["sort_weight", "periods"])  # 不抛


def test_draft_allows_all_fields(db_session):
    course_id = seed_course(db_session, status=CourseStatus.draft)
    course = db_session.get(Course, course_id)
    _service(db_session).assert_content_editable(course, ["title", "introduction", "lecturers"])  # 不抛


def test_offline_allows_all_fields_then_re_review(db_session):
    """先下架再修改：offline 状态解除内容锁（对照范围句「需先下架再修改」）。"""
    course_id = seed_course(db_session, status=CourseStatus.offline)
    course = db_session.get(Course, course_id)
    _service(db_session).assert_content_editable(course, ["title"])  # 不抛


def test_archived_read_only_via_transition_table(db_session):
    """归档后只读：archived 不在任何合法流转的 from_status 中（对状态机而言不可变）。"""
    from app.state_machine import TRANSITIONS

    assert all(t.from_status != "archived" for t in TRANSITIONS)
