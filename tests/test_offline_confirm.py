"""published→offline 的 confirm 闸与受影响报名数（订单范围句逐字：
存在报名中课期时需传 confirm=true，并返回受影响报名数）。"""

import uuid



from app.models import CoursePeriod, CourseRegistration, PeriodStatus as PS
from tests.conftest import (
    SPECIALIST_ID,
    drive_to_published,
    manager,
    post_transition,
    seed_course,
    specialist,
)


def test_offline_without_confirm_rejected_and_reports_affected_count(client, db_session):
    """存在报名中课期、未传 confirm=true → 409 CONFIRM_REQUIRED + 受影响报名数。"""
    course_id = seed_course(
        db_session,
        submitted_by=SPECIALIST_ID,
        period_status=None,  # 先建 finished，再补一个报名中课期
        registrations=0,
    )
    # 追加报名中课期与 2 条报名
    
    

    period = CoursePeriod(course_id=course_id, name="第二期", status=PS.enrolling)
    db_session.add(period)
    db_session.flush()
    for _ in range(2):
        db_session.add(
            CourseRegistration(course_id=course_id, period_id=period.id, member_id=uuid.uuid4(), status="已报名")
        )
    db_session.commit()

    drive_to_published(client, course_id, submitter=specialist(), approver=manager())
    r = post_transition(client, course_id, specialist(), action="offline")
    assert r.status_code == 409, r.text
    detail = r.json()["detail"]
    assert detail["code"] == "CONFIRM_REQUIRED"
    assert detail["affected_registrations"] == 2


def test_offline_with_confirm_returns_affected_registrations(client, db_session):
    """confirm=true → 200 且响应体返回受影响报名数。"""
    
    

    course_id = seed_course(db_session, submitted_by=SPECIALIST_ID)
    period = CoursePeriod(course_id=course_id, name="第一期", status=PS.enrolling)
    db_session.add(period)
    db_session.flush()
    for _ in range(3):
        db_session.add(
            CourseRegistration(course_id=course_id, period_id=period.id, member_id=uuid.uuid4(), status="已报名")
        )
    db_session.commit()

    drive_to_published(client, course_id, submitter=specialist(), approver=manager())
    r = post_transition(client, course_id, specialist(), action="offline", confirm=True)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["to_status"] == "offline"
    assert body["affected_registrations"] == 3


def test_offline_without_registrations_needs_no_confirm(client, db_session):
    """无报名中课期 → 不需要 confirm，直接下架成功。"""
    course_id = seed_course(db_session, submitted_by=SPECIALIST_ID, registrations=0)
    drive_to_published(client, course_id, submitter=specialist(), approver=manager())
    r = post_transition(client, course_id, specialist(), action="offline")
    assert r.status_code == 200, r.text
    assert r.json()["affected_registrations"] == 0


def test_confirm_false_is_not_confirm(client, db_session):
    """confirm=false 与缺省等价：仍被 409 拦截。"""
    
    

    course_id = seed_course(db_session, submitted_by=SPECIALIST_ID)
    period = CoursePeriod(course_id=course_id, name="第一期", status=PS.enrolling)
    db_session.add(period)
    db_session.flush()
    db_session.add(
        CourseRegistration(course_id=course_id, period_id=period.id, member_id=uuid.uuid4(), status="已报名")
    )
    db_session.commit()
    drive_to_published(client, course_id, submitter=specialist(), approver=manager())
    r = post_transition(client, course_id, specialist(), action="offline", confirm=False)
    assert r.status_code == 409
    assert r.json()["detail"]["code"] == "CONFIRM_REQUIRED"
