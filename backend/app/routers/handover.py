"""仪式物资收尾交接接口。

路由统一挂在 /api/_handover 前缀下，与通用资源路由 /api/{module} 区分，
避免被动态模块路径抢先匹配。动作接口沿用 {ok, message, ...} 的返回结构。
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app.services.handover import DECISION_DEFER, DECISION_INCLUDE, handover_service

router = APIRouter(prefix="/api/_handover", tags=["物资收尾交接"])


class OpenHandoverPayload(BaseModel):
    ceremony_id: int
    equipment_ids: list[int] = Field(default_factory=list)
    session_no: str | None = None


class CeremonyPayload(BaseModel):
    ceremony_id: int


class ReturnPayload(BaseModel):
    equipment_id: int
    ceremony_id: int | None = None


class AdjudicatePayload(BaseModel):
    ceremony_id: int
    equipment_id: int
    decision: str


class SupplementPayload(BaseModel):
    ceremony_id: int
    equipment_id: int
    reason: str | None = None


class SupplementIdPayload(BaseModel):
    supplement_id: int


def _error(exc: ValueError) -> HTTPException:
    return HTTPException(status_code=400, detail=str(exc))


# ── 交接单 ─────────────────────────────────────
@router.post("/orders/open")
def open_handover(payload: OpenHandoverPayload) -> dict[str, Any]:
    """打开（或重新打开）某场仪式的物资收尾交接，重复打开返回同一张单。"""
    try:
        order = handover_service.open_handover(
            payload.ceremony_id,
            payload.equipment_ids or None,
            payload.session_no,
        )
    except ValueError as exc:
        raise _error(exc)
    return {"ok": True, "message": "物资收尾交接已打开", "order": order}


@router.post("/orders/complete")
def complete_handover(payload: CeremonyPayload) -> dict[str, Any]:
    """正式结束本次物资交接；重复提交返回同一份收尾结果。"""
    try:
        order = handover_service.complete_handover(payload.ceremony_id)
    except ValueError as exc:
        raise _error(exc)
    return {"ok": True, "message": "本次物资交接已结束", "order": order}


@router.get("/orders")
def list_orders(
    ceremony_id: int | None = None,
    session_no: str | None = None,
    status: str | None = None,
) -> dict[str, Any]:
    """按场次/状态查询交接单，不同场次的交接记录分开查。"""
    items = handover_service.list_orders(
        ceremony_id=ceremony_id, session_no=session_no, status=status)
    return {"ok": True, "items": items, "total": len(items)}


# ── 归还结果 ───────────────────────────────────
@router.post("/returns/register")
def register_return(payload: ReturnPayload) -> dict[str, Any]:
    """登记（或取回）器材回库办理结果，同一器材只回库一次。"""
    try:
        record, reused = handover_service.register_return(
            payload.equipment_id, payload.ceremony_id)
    except ValueError as exc:
        raise _error(exc)
    message = "已存在回库记录，复用原办理结果" if reused else "器材回库结果已登记"
    return {"ok": True, "message": message, "reused": reused, "return_record": record}


@router.get("/returns")
def list_returns(
    ceremony_id: int | None = None,
    equipment_id: int | None = None,
) -> dict[str, Any]:
    """查询归还结果，可按仪式场次或器材过滤。"""
    items = handover_service.list_returns(
        ceremony_id=ceremony_id, equipment_id=equipment_id)
    return {"ok": True, "items": items, "total": len(items)}


@router.get("/returns/pending")
def pending_adjudications(ceremony_id: int) -> dict[str, Any]:
    """列出本场尚未裁定「计入本次/留待补交」的回库记录。"""
    items = handover_service.pending_adjudications(ceremony_id)
    return {"ok": True, "items": items, "total": len(items)}


@router.post("/returns/adjudicate")
def adjudicate_return(payload: AdjudicatePayload) -> dict[str, Any]:
    """裁定一件已回库器材计入本次交接，还是留待补交。"""
    if payload.decision not in (DECISION_INCLUDE, DECISION_DEFER):
        raise HTTPException(
            status_code=400,
            detail=f"裁定口径无效，仅支持：{DECISION_INCLUDE}、{DECISION_DEFER}",
        )
    try:
        record = handover_service.adjudicate_return(
            payload.ceremony_id, payload.equipment_id, payload.decision)
    except ValueError as exc:
        raise _error(exc)
    return {"ok": True, "message": f"归还结果已裁定为「{payload.decision}」", "return_record": record}


# ── 补交 ───────────────────────────────────────
@router.post("/supplements/register")
def register_supplement(payload: SupplementPayload) -> dict[str, Any]:
    """从原交接单查缺项并办理补交，重复办理同一件器材返回原补交单。"""
    try:
        supplement = handover_service.register_supplement(
            payload.ceremony_id, payload.equipment_id, payload.reason or "")
    except ValueError as exc:
        raise _error(exc)
    return {"ok": True, "message": "补交已登记", "supplement": supplement}


@router.post("/supplements/complete")
def complete_supplement(payload: SupplementIdPayload) -> dict[str, Any]:
    """确认补交实物已到位。"""
    try:
        supplement = handover_service.complete_supplement(payload.supplement_id)
    except ValueError as exc:
        raise _error(exc)
    return {"ok": True, "message": "补交实物已确认到位", "supplement": supplement}


@router.get("/supplements")
def list_supplements(
    ceremony_id: int | None = None,
    handover_id: int | None = None,
    status: str | None = None,
) -> dict[str, Any]:
    """查询补交记录，可按场次/交接单/状态过滤。"""
    items = handover_service.list_supplements(
        ceremony_id=ceremony_id, handover_id=handover_id, status=status)
    return {"ok": True, "items": items, "total": len(items)}


@router.get("/outstanding")
def outstanding(ceremony_id: int) -> dict[str, Any]:
    """核对本场尚需补交的实物。"""
    items = handover_service.outstanding(ceremony_id)
    return {"ok": True, "items": items, "total": len(items)}
