"""FastAPI 应用工厂与 transitions 端点。

S2-IAM 接口桩：actor 身份经 X-Actor-Id / X-Actor-Role 请求头传入（真实接入后
替换为 S2-IAM 认证依赖，README 对接点）。每个测试用 build_app() 新建实例，
无共享可变状态。
"""

import uuid

from fastapi import Depends, FastAPI, Header, HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from app.config import database_url
from app.schemas import ContentUpdateRequest, TransitionRequest, TransitionResponse
from app.services.course_state_service import (
    Actor,
    AuthorApprovalError,
    ConfirmRequiredError,
    ContentLockedError,
    CourseNotFoundError,
    CourseStateService,
    InvalidTransitionError,
    ReasonRequiredError,
    RoleForbiddenError,
    SubmitValidationError,
)

ENGINE = create_engine(database_url(), pool_pre_ping=True)
SessionFactory = sessionmaker(bind=ENGINE, expire_on_commit=False)


def get_session() -> Session:
    session = SessionFactory()
    try:
        yield session
        session.rollback()
    finally:
        session.close()


# 角色入站键（HTTP 头仅 ASCII）→ 订单角色名（内部表示逐字为订单原文）
ROLE_BY_KEY = {
    "specialist": "运营专员",
    "manager": "运营主管",
}


def get_current_actor(
    x_actor_id: str = Header(...),
    x_actor_role: str = Header(...),
) -> Actor:
    """S2-IAM 接口桩：真实接入点（认证依赖产出 Actor）。
    请求头传 ASCII 角色键（specialist/manager），此处映射为订单角色名。"""
    try:
        actor_id = uuid.UUID(x_actor_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail={"code": "INVALID_ACTOR"}) from exc
    role = ROLE_BY_KEY.get(x_actor_role)
    if role is None:
        raise HTTPException(status_code=400, detail={"code": "INVALID_ACTOR_ROLE"})
    return Actor(id=actor_id, role=role)


def build_app() -> FastAPI:
    app = FastAPI(title="Course state service")
    app.state.engine = ENGINE

    @app.post(
        "/api/admin/academy/courses/{id}/transitions",
        response_model=TransitionResponse,
    )
    def transition(
        id: uuid.UUID,
        body: TransitionRequest,
        session: Session = Depends(get_session),
        actor: Actor = Depends(get_current_actor),
    ) -> TransitionResponse:
        service = CourseStateService(session)
        try:
            result = service.transition(
                id, actor, body.action, reason=body.reason, confirm=body.confirm
            )
        except InvalidTransitionError as exc:
            raise HTTPException(
                status_code=409,
                detail={"code": "ACAD_COURSE_INVALID_TRANSITION", "from_status": exc.from_status, "action": exc.action},
            ) from exc
        except AuthorApprovalError as exc:
            raise HTTPException(
                status_code=403,
                detail={"code": "APPROVER_IS_AUTHOR", "course_id": str(exc.course_id)},
            ) from exc
        except RoleForbiddenError as exc:
            raise HTTPException(
                status_code=403,
                detail={"code": "ROLE_FORBIDDEN", "required_role": exc.required_role},
            ) from exc
        except ReasonRequiredError as exc:
            raise HTTPException(status_code=422, detail={"code": "REASON_REQUIRED"}) from exc
        except SubmitValidationError as exc:
            raise HTTPException(
                status_code=422,
                detail={"code": "SUBMIT_VALIDATION_FAILED", "missing_items": exc.missing_items},
            ) from exc
        except ConfirmRequiredError as exc:
            raise HTTPException(
                status_code=409,
                detail={
                    "code": "CONFIRM_REQUIRED",
                    "affected_registrations": exc.affected_registrations,
                },
            ) from exc
        except ContentLockedError as exc:
            raise HTTPException(
                status_code=409,
                detail={"code": "ACAD_COURSE_CONTENT_LOCKED", "locked_fields": exc.locked_fields},
            ) from exc
        except CourseNotFoundError as exc:
            raise HTTPException(status_code=404, detail={"code": "COURSE_NOT_FOUND"}) from exc

        return TransitionResponse(
            course_id=str(result.course_id),
            action=result.action,
            from_status=result.from_status,
            to_status=result.to_status,
            affected_registrations=result.affected_registrations,
        )

    @app.patch("/api/admin/academy/courses/{id}/content")
    def update_content(
        id: uuid.UUID,
        body: ContentUpdateRequest,
        session: Session = Depends(get_session),
    ) -> dict:
        """内容编辑（published 内容锁的执行路径：published 下仅 sort_weight 可改，
        其余字段需先下架再修改；详见 README 流转规则表）。"""
        service = CourseStateService(session)
        try:
            course = service.update_content(
                id,
                body.model_dump(exclude_unset=True),
            )
        except ContentLockedError as exc:
            raise HTTPException(
                status_code=409,
                detail={"code": "ACAD_COURSE_CONTENT_LOCKED", "locked_fields": exc.locked_fields},
            ) from exc
        except CourseNotFoundError as exc:
            raise HTTPException(status_code=404, detail={"code": "COURSE_NOT_FOUND"}) from exc
        return {
            "id": str(course.id),
            "title": course.title,
            "category": course.category,
            "introduction": course.introduction,
            "sort_weight": course.sort_weight,
            "status": course.status.value,
        }

    return app
