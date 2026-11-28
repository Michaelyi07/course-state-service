"""pytest 基础设施：每个会话在真实 PostgreSQL 16 上重建测试库并跑 Alembic 迁移
（不使用 create_all 绕过迁移）；每个测试在干净表集上运行，app 经 build_app() 工厂新建。

DATABASE_URL 由本文件在导入 app 之前设置（配置只从环境变量读取）。
"""

import os
import uuid

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, select, text
from sqlalchemy.orm import sessionmaker

TEST_DB = "acad_1884_test"
# 连接参数只从环境变量读取（配置/密钥 env-only 约定），代码不落任何主机:端口字面量
_PG_HOST = os.environ.get("TEST_PG_HOST", "localhost")
_PG_PORT = os.environ.get("TEST_PG_PORT", "5433")
BASE_DSN = f"postgresql+psycopg://postgres@{_PG_HOST}:{_PG_PORT}/postgres"
TEST_DSN = f"postgresql+psycopg://postgres@{_PG_HOST}:{_PG_PORT}/{TEST_DB}"

# 必须先于 app 导入设置（app.config 在导入时读环境变量）
os.environ["DATABASE_URL"] = TEST_DSN

from fastapi.testclient import TestClient  # noqa: E402

from app.main import build_app  # noqa: E402
from app.models import (  # noqa: E402
    Course,
    CourseEventOutbox,
    CourseLecturer,
    CoursePeriod,
    CourseRegistration,
    CourseStatus,
    CourseTransitionAudit,
    PeriodStatus,
)
from app.services.course_state_service import Actor  # noqa: E402
from app.state_machine import (  # noqa: E402
    ROLE_MANAGER,
    ROLE_SPECIALIST,
    status_write_context,
)

admin_engine = create_engine(BASE_DSN, isolation_level="AUTOCOMMIT")


def _recreate_db() -> None:
    with admin_engine.connect() as conn:
        conn.execute(text(f'DROP DATABASE IF EXISTS "{TEST_DB}" WITH (FORCE)'))
        conn.execute(text(f'CREATE DATABASE "{TEST_DB}" ENCODING \'UTF8\''))


def _run_migrations() -> None:
    cfg = Config("alembic.ini")
    os.environ["DATABASE_URL"] = TEST_DSN
    command.upgrade(cfg, "head")


@pytest.fixture(scope="session", autouse=True)
def prepared_database():
    _recreate_db()
    _run_migrations()
    yield


@pytest.fixture()
def db_session():
    factory = sessionmaker(bind=create_engine(TEST_DSN))
    session = factory()
    try:
        yield session
    finally:
        session.rollback()
        session.close()
        with create_engine(TEST_DSN).begin() as conn:
            conn.execute(
                text(
                    "TRUNCATE courses, course_periods, course_lecturers, "
                    "course_transition_audits, course_event_outbox, "
                    "course_registrations RESTART IDENTITY CASCADE"
                )
            )


@pytest.fixture()
def client(db_session):
    app = build_app()
    with TestClient(app) as c:
        yield c


# ---------- 造数助手（虚构数据） ----------

def uid() -> uuid.UUID:
    return uuid.uuid4()


SPECIALIST_ID = uid()
MANAGER_ID = uid()
OTHER_MANAGER_ID = uid()


def specialist() -> Actor:
    return Actor(id=SPECIALIST_ID, role=ROLE_SPECIALIST)


def manager(actor_id: uuid.UUID | None = None) -> Actor:
    return Actor(id=actor_id or MANAGER_ID, role=ROLE_MANAGER)


def seed_course(
    db_session,
    *,
    title: str = "会员运营实操入门",
    category: str = "运营",
    introduction: str = "面向新会员企业的运营实操课程",
    status: CourseStatus = CourseStatus.draft,
    submitted_by: uuid.UUID | None = None,
    with_lecturer: bool = True,
    with_period: bool = True,
    period_status: PeriodStatus | None = None,
    registrations: int = 0,
) -> uuid.UUID:
    # 造数走 status_write_context（fixture 专用通道；生产代码只能经 CourseStateService）
    with status_write_context():
        course = Course(
            title=title,
            category=category,
            introduction=introduction,
            status=status,
            submitted_by=submitted_by,
            created_by=SPECIALIST_ID,
        )
    db_session.add(course)
    db_session.flush()
    if with_lecturer:
        db_session.add(CourseLecturer(course_id=course.id, name="张老师", created_by=SPECIALIST_ID))
    if with_period:
        db_session.add(
            CoursePeriod(
                course_id=course.id,
                name="第一期",
                status=period_status or PeriodStatus.finished,
                created_by=SPECIALIST_ID,
            )
        )
    db_session.flush()
    if registrations > 0:
        period = db_session.scalars(
            select(CoursePeriod).where(CoursePeriod.course_id == course.id)
        ).first()
        for i in range(registrations):
            db_session.add(
                CourseRegistration(
                    course_id=course.id,
                    period_id=period.id,
                    member_id=uid(),
                    status="已报名",
                    created_by=SPECIALIST_ID,
                )
            )
    db_session.commit()
    return course.id


_ROLE_KEY = {"运营专员": "specialist", "运营主管": "manager"}


def auth(actor: Actor) -> dict:
    return {"X-Actor-Id": str(actor.id), "X-Actor-Role": _ROLE_KEY[actor.role]}


def post_transition(client, course_id: uuid.UUID, actor: Actor, **body) -> object:
    return client.post(
        f"/api/admin/academy/courses/{course_id}/transitions",
        json=body,
        headers=auth(actor),
    )


def patch_content(client, course_id: uuid.UUID, payload: dict) -> object:
    return client.patch(
        f"/api/admin/academy/courses/{course_id}/content",
        json=payload,
    )


def drive_to_published(client, course_id: uuid.UUID, *, submitter: Actor, approver: Actor) -> None:
    r = post_transition(client, course_id, submitter, action="submit")
    assert r.status_code == 200, r.text
    r = post_transition(client, course_id, approver, action="publish")
    assert r.status_code == 200, r.text
