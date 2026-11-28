"""请求/响应模型（接口契约：POST /api/admin/academy/courses/{id}/transitions，
请求体 {action, reason, confirm}）。"""

from pydantic import BaseModel, Field


class TransitionRequest(BaseModel):
    action: str = Field(..., examples=["submit", "publish", "reject", "offline", "re-review", "archive"])
    reason: str | None = Field(None, description="驳回必填；其余流转可选")
    confirm: bool | None = Field(None, description="存在报名中课期时下架必须传 true")


class ContentUpdateRequest(BaseModel):
    """published 状态下仅 sort_weight（与课期）可改；其余字段需先下架再修改。"""

    title: str | None = Field(None, max_length=200)
    category: str | None = Field(None, max_length=50)
    introduction: str | None = None
    sort_weight: int | None = None
    lecturer_names: list[str] | None = None


class TransitionResponse(BaseModel):
    course_id: str
    action: str
    from_status: str
    to_status: str
    affected_registrations: int | None = None


class ErrorResponse(BaseModel):
    code: str
    detail: str | None = None
    missing_items: list[str] | None = None
    affected_registrations: int | None = None
