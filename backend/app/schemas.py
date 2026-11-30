"""通用接口契约；模块字段由领域服务持有，不再为每个模块复制一份模型类。"""
from __future__ import annotations

from typing import Any, Generic, TypeVar

from pydantic import BaseModel, Field

T = TypeVar("T")


class PageResult(BaseModel, Generic[T]):
    items: list[T]
    total: int
    page: int = 1
    size: int = 20


class ActionResult(BaseModel):
    ok: bool
    message: str
    entry: dict[str, Any] | None = None


class EntryPayload(BaseModel):
    values: dict[str, Any] = Field(default_factory=dict)
    remark: str | None = None


class ActionPayload(BaseModel):
    action: str
    remark: str | None = None


class SubmissionPreparePayload(BaseModel):
    """批量开具送审凭据：值班员多选站点一次提交。"""
    station_codes: list[str] = Field(default_factory=list)
    eval_round: str | None = None


class SubmissionSubmitPayload(BaseModel):
    """送审凭据提交：可按站点或单号接续办理。"""
    station_codes: list[str] = Field(default_factory=list)
    ticket_nos: list[str] = Field(default_factory=list)
    eval_round: str | None = None


class ScoreCorrectionPayload(BaseModel):
    """评分负责人提交的更正评分。"""
    station_code: str
    new_score: float
    eval_round: str | None = None


class SubmissionClosePayload(BaseModel):
    reason: str = ""
