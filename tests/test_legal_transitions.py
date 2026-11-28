"""AC-1 前半：6 条合法流转逐条端到端测试（真实 PG16）。"""

import uuid

from tests.conftest import (
    SPECIALIST_ID,
    drive_to_published,
    manager,
    post_transition,
    seed_course,
    specialist,
)


def test_draft_submit_to_pending_review(client, db_session):
    course_id = seed_course(db_session)
    r = post_transition(client, course_id, specialist(), action="submit")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["from_status"] == "draft"
    assert body["to_status"] == "pending_review"
    assert body["action"] == "submit"


def test_pending_review_publish_to_published(client, db_session):
    course_id = seed_course(db_session, submitted_by=SPECIALIST_ID)
    r = post_transition(client, course_id, specialist(), action="submit")
    assert r.status_code == 200
    r = post_transition(client, course_id, manager(), action="publish")
    assert r.status_code == 200, r.text
    assert r.json()["to_status"] == "published"


def test_pending_review_reject_to_draft_with_reason(client, db_session):
    course_id = seed_course(db_session)
    post_transition(client, course_id, specialist(), action="submit")
    r = post_transition(
        client, course_id, manager(), action="reject", reason="简介过于简单，请补充课程大纲"
    )
    assert r.status_code == 200, r.text
    assert r.json()["to_status"] == "draft"


def test_published_offline_to_offline(client, db_session):
    course_id = seed_course(db_session, submitted_by=SPECIALIST_ID)
    drive_to_published(client, course_id, submitter=specialist(), approver=manager())
    r = post_transition(client, course_id, specialist(), action="offline")
    assert r.status_code == 200, r.text
    assert r.json()["to_status"] == "offline"


def test_offline_re_review_to_pending_review(client, db_session):
    course_id = seed_course(db_session, submitted_by=SPECIALIST_ID)
    drive_to_published(client, course_id, submitter=specialist(), approver=manager())
    post_transition(client, course_id, specialist(), action="offline")
    r = post_transition(client, course_id, specialist(), action="re-review")
    assert r.status_code == 200, r.text
    assert r.json()["to_status"] == "pending_review"


def test_offline_archive_to_archived(client, db_session):
    course_id = seed_course(db_session, submitted_by=SPECIALIST_ID)
    drive_to_published(client, course_id, submitter=specialist(), approver=manager())
    post_transition(client, course_id, specialist(), action="offline")
    r = post_transition(client, course_id, manager(), action="archive")
    assert r.status_code == 200, r.text
    assert r.json()["to_status"] == "archived"


def test_archived_is_read_only(client, db_session):
    """归档后只读：任何流转都不可从 archived 发起（409）。"""
    course_id = seed_course(db_session, submitted_by=SPECIALIST_ID)
    drive_to_published(client, course_id, submitter=specialist(), approver=manager())
    post_transition(client, course_id, specialist(), action="offline")
    post_transition(client, course_id, manager(), action="archive")
    for action in ("submit", "publish", "reject", "offline", "re-review", "archive"):
        r = post_transition(client, course_id, manager(), action=action)
        assert r.status_code == 409, (action, r.text)
        assert r.json()["detail"]["code"] == "ACAD_COURSE_INVALID_TRANSITION"
    # 未知的 action 同样 409
    r = post_transition(client, course_id, manager(), action="unknown-action")
    assert r.status_code == 409
    assert r.json()["detail"]["code"] == "ACAD_COURSE_INVALID_TRANSITION"


def test_missing_course_returns_404(client, db_session):
    r = post_transition(client, uuid.uuid4(), specialist(), action="submit")
    assert r.status_code == 404
