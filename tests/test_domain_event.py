"""领域事件 academy.course.status_changed：每次成功流转同事务落 outbox 一行，
payload 含 course_id / from_status / to_status / action / 操作人 / 原因 / 时间。"""

from sqlalchemy import select

from app.models import CourseEventOutbox
from app.state_machine import EVENT_COURSE_STATUS_CHANGED
from tests.conftest import SPECIALIST_ID, manager, post_transition, seed_course, specialist


def events(db_session, course_id):
    return db_session.scalars(
        select(CourseEventOutbox)
        .where(CourseEventOutbox.course_id == course_id)
        .order_by(CourseEventOutbox.created_at)
    ).all()


def test_one_event_per_transition_with_payload(client, db_session):
    course_id = seed_course(db_session, submitted_by=SPECIALIST_ID)
    post_transition(client, course_id, specialist(), action="submit")
    post_transition(client, course_id, manager(), action="publish")

    evs = events(db_session, course_id)
    assert len(evs) == 2
    for ev in evs:
        assert ev.event_type == EVENT_COURSE_STATUS_CHANGED

    p0, p1 = evs[0].payload, evs[1].payload
    assert p0["course_id"] == str(course_id)
    assert (p0["from_status"], p0["to_status"], p0["action"]) == ("draft", "pending_review", "submit")
    assert p0["operator_id"] == str(SPECIALIST_ID)
    assert p0["operator_role"] == "运营专员"
    assert p1["action"] == "publish"
    assert (p1["from_status"], p1["to_status"]) == ("pending_review", "published")
    assert "occurred_at" in p1 and p1["occurred_at"]


def test_reject_reason_lands_in_event_payload(client, db_session):
    course_id = seed_course(db_session, submitted_by=SPECIALIST_ID)
    post_transition(client, course_id, specialist(), action="submit")
    post_transition(client, course_id, manager(), action="reject", reason="请补充大纲")
    evs = events(db_session, course_id)
    assert evs[1].payload["reason"] == "请补充大纲"
