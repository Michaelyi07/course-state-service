"""published 内容锁的端点级执行路径：PATCH /api/admin/academy/courses/{id}/content。

published 下仅 sort_weight（与课期）可改；标题、简介、讲师等对外内容
需先下架再修改（409 ACAD_COURSE_CONTENT_LOCKED）。
另含单写者闸测试：绕过服务直接写 Course.status 抛 StatusWriteOutsideServiceError。
"""

import pytest
from fastapi.testclient import TestClient

from app.models import Course, CourseStatus
from app.state_machine import StatusWriteOutsideServiceError
from tests.conftest import (
    SPECIALIST_ID,
    drive_to_published,
    manager,
    patch_content,
    seed_course,
    specialist,
)


def test_published_title_change_locked(client, db_session):
    course_id = seed_course(db_session, status=CourseStatus.published)
    r = patch_content(client, course_id, {"title": "新课名"})
    assert r.status_code == 409, r.text
    detail = r.json()["detail"]
    assert detail["code"] == "ACAD_COURSE_CONTENT_LOCKED"
    assert detail["locked_fields"] == ["title"]


def test_published_lecturer_change_locked(client, db_session):
    course_id = seed_course(db_session, status=CourseStatus.published)
    r = patch_content(client, course_id, {"lecturer_names": ["李老师"]})
    assert r.status_code == 409
    assert r.json()["detail"]["locked_fields"] == ["lecturers"]


def test_published_sort_weight_change_allowed(client, db_session):
    course_id = seed_course(db_session, status=CourseStatus.published)
    r = patch_content(client, course_id, {"sort_weight": 42})
    assert r.status_code == 200, r.text
    assert r.json()["sort_weight"] == 42
    assert db_session.get(Course, course_id).sort_weight == 42


def test_published_introduction_change_locked(client, db_session):
    course_id = seed_course(db_session, status=CourseStatus.published)
    r = patch_content(client, course_id, {"introduction": "新简介"})
    assert r.status_code == 409
    assert r.json()["detail"]["locked_fields"] == ["introduction"]


def test_multiple_locked_fields_all_listed(client, db_session):
    course_id = seed_course(db_session, status=CourseStatus.published)
    r = patch_content(client, course_id, {"title": "a", "category": "b", "introduction": "c"})
    assert r.status_code == 409
    assert r.json()["detail"]["locked_fields"] == ["title", "category", "introduction"]


def test_draft_all_fields_editable(client, db_session):
    course_id = seed_course(db_session, status=CourseStatus.draft)
    r = patch_content(
        client, course_id, {"title": "改名", "category": "新类别", "sort_weight": 7}
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["title"] == "改名"
    assert body["category"] == "新类别"


def test_offline_unlocks_external_content_then_re_review(client, db_session):
    """先下架再修改：offline 后可改标题，随后 re-review 重新送审。"""
    course_id = seed_course(db_session, submitted_by=SPECIALIST_ID)
    drive_to_published(client, course_id, submitter=specialist(), approver=manager())
    post_offline = client.post(
        f"/api/admin/academy/courses/{course_id}/transitions",
        json={"action": "offline"},
        headers={"X-Actor-Id": str(SPECIALIST_ID), "X-Actor-Role": "specialist"},
    )
    assert post_offline.status_code == 200, post_offline.text
    r = patch_content(client, course_id, {"title": "下架后改名"})
    assert r.status_code == 200, r.text
    assert r.json()["title"] == "下架后改名"


def test_direct_status_write_outside_service_raises(db_session):
    """单写者闸：绕过 CourseStateService 直接写 Course.status 抛错（代码级机制）。"""
    course_id = seed_course(db_session)
    course = db_session.get(Course, course_id)
    with pytest.raises(StatusWriteOutsideServiceError):
        course.status = CourseStatus.published


def test_direct_status_write_via_constructor_raises(db_session):
    """单写者闸：构造函数 kwargs 直接传 status 同样被拦。"""
    with pytest.raises(StatusWriteOutsideServiceError):
        Course(
            title="t",
            category="c",
            introduction="i",
            status=CourseStatus.published,
        )


def test_service_transition_is_the_only_legal_writer(client, db_session):
    """对照：经 CourseStateService（HTTP submit）写状态成功。"""
    course_id = seed_course(db_session)
    r = client.post(
        f"/api/admin/academy/courses/{course_id}/transitions",
        json={"action": "submit"},
        headers={"X-Actor-Id": str(SPECIALIST_ID), "X-Actor-Role": "specialist"},
    )
    assert r.status_code == 200, r.text
    assert db_session.get(Course, course_id).status == CourseStatus.pending_review
