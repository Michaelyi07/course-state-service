"""AC-2：提交人不能审批自己提交的课程（403 APPROVER_IS_AUTHOR）。"""

from tests.conftest import (
    MANAGER_ID,
    SPECIALIST_ID,
    manager,
    post_transition,
    seed_course,
    specialist,
)


def test_submitter_cannot_approve_own_submission(client, db_session):
    """提交人（运营专员）审批自己提交的课程 → 403 APPROVER_IS_AUTHOR。"""
    course_id = seed_course(db_session, submitted_by=SPECIALIST_ID)
    r = post_transition(client, course_id, specialist(), action="submit")
    assert r.status_code == 200
    r = post_transition(client, course_id, specialist(), action="publish")
    assert r.status_code == 403, r.text
    assert r.json()["detail"]["code"] == "APPROVER_IS_AUTHOR"


def test_author_with_manager_role_still_403(client, db_session):
    """提交人记录为运营主管本人 → 持主管角色的同一人审批仍 403
    （提交人排除先于角色检查：即使角色合法，作者身份即拒绝）。
    课程直接 seed 到 pending_review（提交人记录为该主管）。"""
    from app.models import CourseStatus

    course_id = seed_course(
        db_session, status=CourseStatus.pending_review, submitted_by=MANAGER_ID
    )
    r = post_transition(client, course_id, manager(), action="publish")
    assert r.status_code == 403, r.text
    assert r.json()["detail"]["code"] == "APPROVER_IS_AUTHOR"


def test_non_author_manager_approves_fine(client, db_session):
    """非提交人的运营主管审批 → 200 published（对照通过路径）。"""
    course_id = seed_course(db_session, submitted_by=SPECIALIST_ID)
    r = post_transition(client, course_id, specialist(), action="submit")
    assert r.status_code == 200
    r = post_transition(client, course_id, manager(), action="publish")
    assert r.status_code == 200, r.text
    assert r.json()["to_status"] == "published"


def test_non_author_specialist_cannot_publish_role_forbidden(client, db_session):
    """非提交人的运营专员 publish → 403 ROLE_FORBIDDEN（角色不合法）。
    课程直接 seed 到 pending_review（提交人记录为运营主管，专员非作者）。"""
    from app.models import CourseStatus

    course_id = seed_course(
        db_session, status=CourseStatus.pending_review, submitted_by=MANAGER_ID
    )
    r = post_transition(client, course_id, specialist(), action="publish")
    assert r.status_code == 403, r.text
    assert r.json()["detail"]["code"] == "ROLE_FORBIDDEN"
    assert r.json()["detail"]["required_role"] == "运营主管"
