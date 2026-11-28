"""AC-4：缺主讲或缺课期等必填项时提交失败，并返回缺失项清单。"""

from app.models import Course
from tests.conftest import post_transition, seed_course, specialist


def test_missing_lecturer_named_precisely(client, db_session):
    course_id = seed_course(db_session, with_lecturer=False)
    r = post_transition(client, course_id, specialist(), action="submit")
    assert r.status_code == 422, r.text
    detail = r.json()["detail"]
    assert detail["code"] == "SUBMIT_VALIDATION_FAILED"
    assert detail["missing_items"] == ["lecturer"]


def test_missing_period_named_precisely(client, db_session):
    course_id = seed_course(db_session, with_period=False)
    r = post_transition(client, course_id, specialist(), action="submit")
    assert r.status_code == 422, r.text
    assert r.json()["detail"]["missing_items"] == ["course_period"]


def test_missing_title_only_named(client, db_session):
    course_id = seed_course(db_session)
    course = db_session.get(Course, course_id)
    course.title = "   "  # 仅清空标题
    db_session.commit()
    r = post_transition(client, course_id, specialist(), action="submit")
    assert r.status_code == 422, r.text
    assert r.json()["detail"]["missing_items"] == ["title"]


def test_missing_category_only_named(client, db_session):
    course_id = seed_course(db_session)
    course = db_session.get(Course, course_id)
    course.category = ""
    db_session.commit()
    r = post_transition(client, course_id, specialist(), action="submit")
    assert r.status_code == 422, r.text
    assert r.json()["detail"]["missing_items"] == ["category"]


def test_missing_introduction_only_named(client, db_session):
    course_id = seed_course(db_session)
    course = db_session.get(Course, course_id)
    course.introduction = ""
    db_session.commit()
    r = post_transition(client, course_id, specialist(), action="submit")
    assert r.status_code == 422, r.text
    assert r.json()["detail"]["missing_items"] == ["introduction"]


def test_all_missing_returns_every_item(client, db_session):
    course_id = seed_course(
        db_session,
        title="",
        category="",
        introduction="",
        with_lecturer=False,
        with_period=False,
    )
    r = post_transition(client, course_id, specialist(), action="submit")
    assert r.status_code == 422, r.text
    assert r.json()["detail"]["missing_items"] == [
        "title",
        "category",
        "introduction",
        "lecturer",
        "course_period",
    ]


def test_valid_course_submits_with_empty_missing_list(client, db_session):
    course_id = seed_course(db_session)
    r = post_transition(client, course_id, specialist(), action="submit")
    assert r.status_code == 200, r.text
    assert r.json()["to_status"] == "pending_review"
