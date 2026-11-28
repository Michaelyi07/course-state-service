"""Course lifecycle state machine: the transition table is the single source of truth.

The table drives both the runtime service and the exhaustive illegal-transition
tests, so a new legal edge cannot exist untested (see tests/test_illegal_transitions.py).
"""

from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from typing import Callable

# 角色与状态名逐字来自订单范围句
ROLE_SPECIALIST = "运营专员"  # 运营专员：提交
ROLE_MANAGER = "运营主管"  # 运营主管：审批（对外发布 L2 审批）

STATUS_DRAFT = "draft"
STATUS_PENDING_REVIEW = "pending_review"
STATUS_PUBLISHED = "published"
STATUS_OFFLINE = "offline"
STATUS_ARCHIVED = "archived"

ALL_STATUSES = (
    STATUS_DRAFT,
    STATUS_PENDING_REVIEW,
    STATUS_PUBLISHED,
    STATUS_OFFLINE,
    STATUS_ARCHIVED,
)

ACTION_SUBMIT = "submit"
ACTION_PUBLISH = "publish"
ACTION_REJECT = "reject"
ACTION_OFFLINE = "offline"
ACTION_RE_REVIEW = "re-review"
ACTION_ARCHIVE = "archive"

ALL_ACTIONS = (
    ACTION_SUBMIT,
    ACTION_PUBLISH,
    ACTION_REJECT,
    ACTION_OFFLINE,
    ACTION_RE_REVIEW,
    ACTION_ARCHIVE,
)

EVENT_COURSE_STATUS_CHANGED = "academy.course.status_changed"

REGISTRATION_STATUS_ACTIVE = "已报名"  # 报名计数口径常量（唯一字面量来源）


@dataclass(frozen=True)
class Transition:
    from_status: str
    action: str
    to_status: str
    required_role: str | None  # None = 任一已认证运营角色
    guard: str | None  # 守卫名，见 CourseStateService


# 六条合法流转（订单范围句逐字）
TRANSITIONS: tuple[Transition, ...] = (
    # 运营专员提交，校验必填：标题、类别、简介、至少 1 名主讲、至少 1 个课期
    Transition(STATUS_DRAFT, ACTION_SUBMIT, STATUS_PENDING_REVIEW, ROLE_SPECIALIST, "submit_completeness"),
    # 运营主管审批通过（对外发布 L2 审批），提交人不能审批自己提交的课程
    Transition(STATUS_PENDING_REVIEW, ACTION_PUBLISH, STATUS_PUBLISHED, ROLE_MANAGER, "author_exclusion"),
    # 驳回，必须填写驳回原因
    Transition(STATUS_PENDING_REVIEW, ACTION_REJECT, STATUS_DRAFT, ROLE_MANAGER, "reason_required"),
    # 下架，存在报名中课期时需传 confirm=true，并返回受影响报名数
    Transition(STATUS_PUBLISHED, ACTION_OFFLINE, STATUS_OFFLINE, None, "offline_confirm"),
    # 重新上架需再次审批
    Transition(STATUS_OFFLINE, ACTION_RE_REVIEW, STATUS_PENDING_REVIEW, ROLE_SPECIALIST, None),
    # 归档后只读
    Transition(STATUS_OFFLINE, ACTION_ARCHIVE, STATUS_ARCHIVED, None, None),
)

TRANSITION_INDEX: dict[tuple[str, str], Transition] = {
    (t.from_status, t.action): t for t in TRANSITIONS
}


def find_transition(from_status: str, action: str) -> Transition | None:
    return TRANSITION_INDEX.get((from_status, action))


def actor_has_role(actor_role: str | None, required_role: str | None) -> bool:
    if required_role is None:
        # 任一已认证运营角色即可
        return actor_role in (ROLE_SPECIALIST, ROLE_MANAGER)
    return actor_role == required_role


def published_editable_fields() -> frozenset[str]:
    """published 状态下只允许改 sort_weight 和课期。"""
    return frozenset({"sort_weight", "periods"})


# 供类型标注/扩展使用（守卫签名一致性由测试锁定）
GuardFn = Callable[..., None]


# ---------- 单写者机制（订单范围句：所有状态变化只能经 CourseStateService 完成） ----------

_STATUS_WRITE_ALLOWED: ContextVar[bool] = ContextVar("course_status_write_allowed", default=False)


class StatusWriteOutsideServiceError(RuntimeError):
    """绕过 CourseStateService 直接写课程状态（代码级单写者闸）。"""

    def __init__(self) -> None:
        super().__init__(
            "course status must only be written through CourseStateService.transition()"
        )


@contextmanager
def status_write_context():
    """仅供 CourseStateService.transition() 与测试造数（fixture/seed）打开；
    生产代码中唯一合法的调用方是服务本身。"""
    token = _STATUS_WRITE_ALLOWED.set(True)
    try:
        yield
    finally:
        _STATUS_WRITE_ALLOWED.reset(token)
