"""CourseStateService：课程状态流转的唯一写者（订单范围句：所有状态变化只能经它完成）。

流转表见 app/state_machine.py。守卫、审计（与状态变更同事务）、领域事件都在本服务内。
S2-IAM / S2-AUDIT / S6-ACAD-004 为接口桩（README 写明对接点）。
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime, timezone

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import (
    Course,
    CourseEventOutbox,
    CourseLecturer,
    CoursePeriod,
    CourseRegistration,
    CourseStatus,
    CourseTransitionAudit,
    PeriodStatus,
)
from app.state_machine import (
    ACTION_ARCHIVE,
    ACTION_OFFLINE,
    ACTION_PUBLISH,
    ACTION_REJECT,
    ACTION_SUBMIT,
    EVENT_COURSE_STATUS_CHANGED,
    REGISTRATION_STATUS_ACTIVE,
    ROLE_MANAGER,
    STATUS_ARCHIVED,
    find_transition,
    actor_has_role,
    published_editable_fields,
    status_write_context,
)


class InvalidTransitionError(Exception):
    """非法流转（含未知 action）：409 ACAD_COURSE_INVALID_TRANSITION。"""

    def __init__(self, from_status: str, action: str) -> None:
        self.from_status = from_status
        self.action = action
        super().__init__(f"invalid transition: {from_status} + {action}")


class AuthorApprovalError(Exception):
    """提交人审批自己提交的课程：403 APPROVER_IS_AUTHOR。"""

    def __init__(self, course_id: uuid.UUID, actor_id: uuid.UUID) -> None:
        self.course_id = course_id
        self.actor_id = actor_id
        super().__init__("approver is the author of the submission")


class ReasonRequiredError(Exception):
    """驳回必须填写驳回原因：422 REASON_REQUIRED。"""

    def __init__(self) -> None:
        super().__init__("reason is required for rejection")


class SubmitValidationError(Exception):
    """提交校验失败：422 + 结构化缺失清单 missing_items（订单 AC-4）。"""

    def __init__(self, missing_items: list[str]) -> None:
        self.missing_items = missing_items
        super().__init__("submit validation failed: " + ", ".join(missing_items))


class ConfirmRequiredError(Exception):
    """存在报名中课期但未传 confirm=true：409 CONFIRM_REQUIRED。"""

    def __init__(self, affected_registrations: int) -> None:
        self.affected_registrations = affected_registrations
        super().__init__("confirm=true required to offline with enrolling periods")


class ContentLockedError(Exception):
    """published 状态下修改对外内容：409 ACAD_COURSE_CONTENT_LOCKED（需先下架再修改）。"""

    def __init__(self, locked_fields: list[str]) -> None:
        self.locked_fields = locked_fields
        super().__init__("published course content is locked: " + ", ".join(locked_fields))


class CourseNotFoundError(Exception):
    def __init__(self, course_id: uuid.UUID) -> None:
        self.course_id = course_id
        super().__init__("course not found")


class RoleForbiddenError(Exception):
    def __init__(self, actor_role: str | None, required_role: str) -> None:
        self.actor_role = actor_role
        self.required_role = required_role
        super().__init__(f"role {actor_role!r} cannot perform this transition")


@dataclass(frozen=True)
class Actor:
    """S2-IAM 接口桩：身份与角色（真实接入后由认证依赖产出）。"""

    id: uuid.UUID
    role: str


@dataclass(frozen=True)
class TransitionResult:
    course_id: uuid.UUID
    action: str
    from_status: str
    to_status: str
    affected_registrations: int | None = None  # 仅 offline（confirm=true）返回


class CourseStateService:
    """所有状态变化的唯一入口；每次流转写审计日志并发领域事件（同事务）。"""

    def __init__(self, session: Session) -> None:
        self._session = session

    # ---------- 对外主入口 ----------

    def transition(
        self,
        course_id: uuid.UUID,
        actor: Actor,
        action: str,
        reason: str | None = None,
        confirm: bool | None = None,
    ) -> TransitionResult:
        course = self._load_course(course_id)
        from_status = course.status.value

        t = find_transition(from_status, action)
        if t is None:
            # 非法流转：409 ACAD_COURSE_INVALID_TRANSITION；不写任何审计/事件
            raise InvalidTransitionError(from_status, action)

        if t.guard == "author_exclusion" and actor.id == course.submitted_by:
            # 提交人不能审批自己提交的课程（此检查先于角色检查，按标书承诺）
            raise AuthorApprovalError(course.id, actor.id)

        if not actor_has_role(actor.role, t.required_role):
            raise RoleForbiddenError(actor.role, t.required_role or "(any operator role)")

        affected: int | None = None
        if t.guard == "submit_completeness":
            self._guard_submit_completeness(course)
        elif t.guard == "reason_required":
            if not reason or not reason.strip():
                raise ReasonRequiredError()
        elif t.guard == "offline_confirm":
            affected = self._guard_offline_confirm(course, confirm)

        to_status = t.to_status
        # 单写者：状态写入仅在服务上下文内合法（其余代码写 status 会抛错）
        with status_write_context():
            course.status = CourseStatus(to_status)
        if action == ACTION_SUBMIT:
            course.submitted_by = actor.id

        # 审计日志（操作人、前后状态、原因、时间）——与状态变更同事务
        self._write_audit(course, actor, action, from_status, to_status, reason)
        # 领域事件 academy.course.status_changed —— 同事务 outbox 行
        self._write_event(course, actor, action, from_status, to_status, reason)

        self._session.commit()
        return TransitionResult(
            course_id=course.id,
            action=action,
            from_status=from_status,
            to_status=to_status,
            affected_registrations=affected,
        )

    def assert_content_editable(self, course: Course, fields: list[str]) -> None:
        """published 状态下只允许改 sort_weight 和课期；
        标题、简介、讲师等对外内容需先下架再修改（订单范围句）。"""
        if course.status != CourseStatus.published:
            return
        locked = [f for f in fields if f not in published_editable_fields()]
        if locked:
            raise ContentLockedError(locked)

    def update_content(self, course_id: uuid.UUID, payload: dict) -> Course:
        """内容编辑的唯一入口：published 内容锁在此执行（订单范围句）。
        payload 键：title / category / introduction / sort_weight / lecturer_names（可任选）。"""
        course = self._load_course(course_id)
        external_fields: list[str] = []
        if payload.get("title") is not None:
            external_fields.append("title")
        if payload.get("category") is not None:
            external_fields.append("category")
        if payload.get("introduction") is not None:
            external_fields.append("introduction")
        if payload.get("lecturer_names") is not None:
            external_fields.append("lecturers")
        self.assert_content_editable(course, external_fields)

        if payload.get("title") is not None:
            course.title = payload["title"]
        if payload.get("category") is not None:
            course.category = payload["category"]
        if payload.get("introduction") is not None:
            course.introduction = payload["introduction"]
        if payload.get("sort_weight") is not None:
            course.sort_weight = payload["sort_weight"]
        if payload.get("lecturer_names") is not None:
            for lec in self._session.scalars(
                select(CourseLecturer).where(
                    CourseLecturer.course_id == course.id,
                    CourseLecturer.deleted_at.is_(None),
                )
            ).all():
                lec.deleted_at = datetime.now(timezone.utc)  # 软删除旧讲师
            for name in payload["lecturer_names"]:
                self._session.add(CourseLecturer(course_id=course.id, name=name))
        self._session.commit()
        return course

    # ---------- 内部 ----------

    def _load_course(self, course_id: uuid.UUID) -> Course:
        course = self._session.scalars(
            select(Course).where(Course.id == course_id, Course.deleted_at.is_(None))
        ).first()
        if course is None:
            raise CourseNotFoundError(course_id)
        return course

    def _guard_submit_completeness(self, course: Course) -> None:
        """提交校验（订单范围句逐字）：标题、类别、简介、至少 1 名主讲、至少 1 个课期。"""
        missing: list[str] = []
        if not course.title or not course.title.strip():
            missing.append("title")
        if not course.category or not course.category.strip():
            missing.append("category")
        if not course.introduction or not course.introduction.strip():
            missing.append("introduction")
        lecturers = self._session.scalars(
            select(CourseLecturer).where(
                CourseLecturer.course_id == course.id,
                CourseLecturer.deleted_at.is_(None),
            )
        ).all()
        if len(lecturers) < 1:
            missing.append("lecturer")
        periods = self._session.scalars(
            select(CoursePeriod).where(
                CoursePeriod.course_id == course.id,
                CoursePeriod.deleted_at.is_(None),
            )
        ).all()
        if len(periods) < 1:
            missing.append("course_period")
        if missing:
            raise SubmitValidationError(missing)

    def _guard_offline_confirm(self, course: Course, confirm: bool | None) -> int:
        """存在报名中课期时需传 confirm=true；返回受影响报名数。"""
        affected = self.count_active_registrations(course.id)
        if affected > 0 and confirm is not True:
            raise ConfirmRequiredError(affected)
        return affected

    def count_active_registrations(self, course_id: uuid.UUID) -> int:
        """S6-ACAD-004 接口桩：报名中课期的报名数。
        真实报名服务接入时仅替换本查询的数据源（README 对接点）。"""
        return int(
            self._session.scalars(
                select(func.count())
                .select_from(CourseRegistration)
                .join(CoursePeriod, CourseRegistration.period_id == CoursePeriod.id)
                .where(
                    CourseRegistration.course_id == course_id,
                    CoursePeriod.status == PeriodStatus.enrolling,
                    CourseRegistration.status == REGISTRATION_STATUS_ACTIVE,
                    CourseRegistration.deleted_at.is_(None),
                )
            ).one()
        )

    def _write_audit(
        self,
        course: Course,
        actor: Actor,
        action: str,
        from_status: str,
        to_status: str,
        reason: str | None,
    ) -> None:
        self._session.add(
            CourseTransitionAudit(
                course_id=course.id,
                operator_id=actor.id,
                operator_role=actor.role,
                action=action,
                from_status=from_status,
                to_status=to_status,
                reason=reason,
                created_by=actor.id,
            )
        )

    def _write_event(
        self,
        course: Course,
        actor: Actor,
        action: str,
        from_status: str,
        to_status: str,
        reason: str | None,
    ) -> None:
        self._session.add(
            CourseEventOutbox(
                course_id=course.id,
                event_type=EVENT_COURSE_STATUS_CHANGED,
                payload={
                    "course_id": str(course.id),
                    "from_status": from_status,
                    "to_status": to_status,
                    "action": action,
                    "operator_id": str(actor.id),
                    "operator_role": actor.role,
                    "reason": reason,
                    "occurred_at": datetime.now(timezone.utc).isoformat(),
                },
                created_by=actor.id,
            )
        )
