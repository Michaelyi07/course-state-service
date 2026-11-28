"""业务表统一字段（订单统一技术约定）：id(UUID)、org_id、site_id、
created_at、created_by、updated_at、deleted_at（软删除）。"""

import enum
import uuid
from datetime import datetime, timezone

from sqlalchemy import DateTime, Enum, ForeignKey, Integer, String, Text, func
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    pass


class TimestampMixin:
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    created_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=utcnow
    )
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class OrgMixin:
    org_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False, default=uuid.uuid4)
    site_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False, default=uuid.uuid4)


class CourseStatus(str, enum.Enum):
    draft = "draft"
    pending_review = "pending_review"
    published = "published"
    offline = "offline"
    archived = "archived"


class PeriodStatus(str, enum.Enum):
    # 课期状态：报名中 = 仍在收集报名
    enrolling = "报名中"
    started = "已开课"
    finished = "已结束"


from app.state_machine import (
    REGISTRATION_STATUS_ACTIVE,
    StatusWriteOutsideServiceError,
    _STATUS_WRITE_ALLOWED,
)


class Course(OrgMixin, TimestampMixin, Base):
    __tablename__ = "courses"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    category: Mapped[str] = mapped_column(String(50), nullable=False)
    introduction: Mapped[str] = mapped_column(Text, nullable=False)
    # 状态列的写入只经 CourseStateService（单写者）：公开属性带上下文闸
    _status: Mapped[CourseStatus] = mapped_column(
        "status",
        Enum(CourseStatus, name="course_status", native_enum=False),
        nullable=False,
        default=CourseStatus.draft,
    )
    sort_weight: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    submitted_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)

    periods: Mapped[list["CoursePeriod"]] = relationship(
        back_populates="course", cascade="all, delete-orphan"
    )
    lecturers: Mapped[list["CourseLecturer"]] = relationship(
        back_populates="course", cascade="all, delete-orphan"
    )

    @property
    def status(self) -> CourseStatus:
        return self._status

    @status.setter
    def status(self, value: CourseStatus) -> None:
        if not _STATUS_WRITE_ALLOWED.get():
            raise StatusWriteOutsideServiceError()
        self._status = value


class CoursePeriod(OrgMixin, TimestampMixin, Base):
    __tablename__ = "course_periods"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    course_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("courses.id"), nullable=False
    )
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    status: Mapped[PeriodStatus] = mapped_column(
        Enum(PeriodStatus, name="period_status", native_enum=False),
        nullable=False,
        default=PeriodStatus.enrolling,
    )

    course: Mapped[Course] = relationship(back_populates="periods")


class CourseLecturer(OrgMixin, TimestampMixin, Base):
    __tablename__ = "course_lecturers"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    course_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("courses.id"), nullable=False
    )
    name: Mapped[str] = mapped_column(String(100), nullable=False)

    course: Mapped[Course] = relationship(back_populates="lecturers")


class CourseTransitionAudit(OrgMixin, TimestampMixin, Base):
    """审计日志（订单范围句）：操作人、前后状态、原因、时间。
    与状态变更同事务写入（S2-AUDIT 对接点见 README）。"""

    __tablename__ = "course_transition_audits"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    course_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("courses.id"), nullable=False
    )
    operator_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    operator_role: Mapped[str] = mapped_column(String(50), nullable=False)
    action: Mapped[str] = mapped_column(String(50), nullable=False)
    from_status: Mapped[str] = mapped_column(String(50), nullable=False)
    to_status: Mapped[str] = mapped_column(String(50), nullable=False)
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)


class CourseEventOutbox(OrgMixin, TimestampMixin, Base):
    """领域事件 outbox：academy.course.status_changed。
    事件行与状态变更/审计同事务落库，发布器（S2 消息通道对接点）异步投递。"""

    __tablename__ = "course_event_outbox"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    course_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("courses.id"), nullable=False
    )
    event_type: Mapped[str] = mapped_column(String(100), nullable=False)
    payload: Mapped[dict] = mapped_column(JSONB, nullable=False)


class CourseRegistration(OrgMixin, TimestampMixin, Base):
    """S6-ACAD-004 报名表契约的最小桩（仅本单所需的报名计数查询）。
    真实报名表接入时替换 RegistrationCounter 的数据源（README 对接点）。"""

    __tablename__ = "course_registrations"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    course_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("courses.id"), nullable=False
    )
    period_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("course_periods.id"), nullable=False
    )
    member_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    status: Mapped[str] = mapped_column(String(50), nullable=False, default=REGISTRATION_STATUS_ACTIVE)
