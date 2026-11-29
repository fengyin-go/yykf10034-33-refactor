"""器材归还与仪式物资收尾交接服务。

收拢「器材管理-确认归还」与「开闭幕式-完成仪式」共用的办理结果：

  - 归还结果按器材幂等登记：同一话筒只回库一次；归还后没收到响应时，
    重新打开原动作仍取回同一份办理结果，不会产生第二份回库记录；
  - 收尾交接单按仪式场次隔离：办理正式交接必须查到对应器材与仪式，
    下一场同规格器材的领用/归还不计入本场；
  - 交接打开后、正式收尾前完成的回库，可裁定「计入本次」或「留待补交」，
    解决归还确认与收尾交接并发提交时的冲突；
  - 补交单独登记、按场次分开查询，接手人可结束本次交接并核对尚需补交的实物。

确认归还/完成仪式的既有动作与返回结构保持不变，本服务只做挂钩登记。
"""
from __future__ import annotations

import threading
from datetime import datetime
from typing import Any

from app.store import store

# 裁定口径
DECISION_INCLUDE = "计入本次"
DECISION_DEFER = "留待补交"

ORDER_IN_PROGRESS = "进行中"
ORDER_CLOSED = "已结束"

SUPPLEMENT_PENDING = "待补交"
SUPPLEMENT_DONE = "已补交"


class HandoverService:
    """仪式物资收尾交接的领域服务（内存实现，线程安全、全程幂等）。"""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._orders: dict[int, dict[str, Any]] = {}
        self._returns: dict[int, dict[str, Any]] = {}
        self._supplements: dict[int, dict[str, Any]] = {}
        self._order_seq = 0
        self._return_seq = 0
        self._supplement_seq = 0

    # ─────────────────────────────────────────────
    # 测试隔离与基础工具
    # ─────────────────────────────────────────────
    def reset(self) -> None:
        """清空全部交接数据，仅供单元测试做状态隔离。"""
        with self._lock:
            self._orders.clear()
            self._returns.clear()
            self._supplements.clear()
            self._order_seq = 0
            self._return_seq = 0
            self._supplement_seq = 0

    @staticmethod
    def _now() -> str:
        return datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    @staticmethod
    def _require_ceremony(ceremony_id: int) -> dict[str, Any]:
        ceremony = store.find("ceremony", ceremony_id)
        if ceremony is None:
            raise ValueError(f"仪式单 {ceremony_id} 不存在或已归档，无法办理物资交接")
        return ceremony

    @staticmethod
    def _require_equipment(equipment_id: int) -> dict[str, Any]:
        equipment = store.find("equipment", equipment_id)
        if equipment is None:
            raise ValueError(f"器材 {equipment_id} 不存在或已归档，无法计入物资交接")
        return equipment

    @staticmethod
    def _ceremony_label(ceremony: dict[str, Any]) -> str:
        return f"{ceremony.get('仪式类型', '')}（{ceremony.get('举办日期', '')}）"

    @staticmethod
    def _equipment_brief(equipment: dict[str, Any]) -> dict[str, Any]:
        return {
            "equipment_id": int(equipment["id"]),
            "器材名称": str(equipment.get("器材名称", "")),
            "规格型号": str(equipment.get("规格型号", "")),
        }

    def _find_order_by_ceremony(self, ceremony_id: int) -> dict[str, Any] | None:
        for order in self._orders.values():
            if order["ceremony_id"] == ceremony_id:
                return order
        return None

    def _required_ids(self, order: dict[str, Any]) -> list[int]:
        return [item["equipment_id"] for item in order["required_equipment"]]

    def _resolve_ceremony_for_equipment(self, equipment_id: int) -> int | None:
        """归还未显式指定场次时，归入包含该器材且仍在进行中的交接单。"""
        for order in self._orders.values():
            if order["status"] != ORDER_IN_PROGRESS:
                continue
            if equipment_id in self._required_ids(order):
                return int(order["ceremony_id"])
        return None

    def _match_equipment_by_ceremony(self, ceremony: dict[str, Any]) -> list[dict[str, Any]]:
        """未显式给出器材时，按仪式单「物资清单」文本匹配本场器材。"""
        text = str(ceremony.get("物资清单", ""))
        matched: list[dict[str, Any]] = []
        for equipment in store.rows("equipment"):
            name = str(equipment.get("器材名称", ""))
            if name and name in text:
                matched.append(equipment)
        return matched

    # ─────────────────────────────────────────────
    # 收尾交接单：打开 / 重新打开 / 查询
    # ─────────────────────────────────────────────
    def open_handover(
        self,
        ceremony_id: int,
        equipment_ids: list[int] | None = None,
        session_no: str | None = None,
    ) -> dict[str, Any]:
        """打开某场仪式的物资收尾交接；重复打开返回同一张单，不产生第二份收尾。"""
        with self._lock:
            ceremony = self._require_ceremony(ceremony_id)
            existing = self._find_order_by_ceremony(ceremony_id)
            if existing is not None:
                return existing

            if equipment_ids:
                equipments = [self._require_equipment(eq_id) for eq_id in equipment_ids]
            else:
                equipments = self._match_equipment_by_ceremony(ceremony)

            self._order_seq += 1
            order: dict[str, Any] = {
                "id": self._order_seq,
                "ceremony_id": ceremony_id,
                "ceremony_name": self._ceremony_label(ceremony),
                "session_no": session_no or str(ceremony_id),
                "status": ORDER_IN_PROGRESS,
                "required_equipment": [self._equipment_brief(eq) for eq in equipments],
                "opened_at": self._now(),
                "closed_at": None,
                "result_summary": None,
            }
            self._orders[order["id"]] = order

            # 交接打开前已登记的归还（例如响应丢失后重提），在此补挂裁定。
            for equipment in equipments:
                record = self._returns.get(int(equipment["id"]))
                if record is not None and record.get("adjudication") is None:
                    record["ceremony_id"] = ceremony_id
                    record["handover_id"] = order["id"]
                    record["adjudication"] = DECISION_INCLUDE
                    record["adjudicated_at"] = self._now()
            return order

    def ensure_for_ceremony(self, ceremony_id: int) -> dict[str, Any]:
        """完成仪式挂钩：确保该场次存在交接单，已存在则原样返回。"""
        with self._lock:
            existing = self._find_order_by_ceremony(ceremony_id)
            if existing is not None:
                return existing
            return self.open_handover(ceremony_id)

    def list_orders(
        self,
        ceremony_id: int | None = None,
        session_no: str | None = None,
        status: str | None = None,
    ) -> list[dict[str, Any]]:
        """按场次/状态查交接单，不同场次的交接记录分开查。"""
        with self._lock:
            orders = list(self._orders.values())
            if ceremony_id is not None:
                orders = [o for o in orders if o["ceremony_id"] == ceremony_id]
            if session_no is not None:
                orders = [o for o in orders if o["session_no"] == session_no]
            if status is not None:
                orders = [o for o in orders if o["status"] == status]
            return orders

    def get_order(self, handover_id: int) -> dict[str, Any]:
        with self._lock:
            order = self._orders.get(handover_id)
            if order is None:
                raise ValueError(f"物资交接单 {handover_id} 不存在")
            return order

    # ─────────────────────────────────────────────
    # 器材归还：幂等登记（同一器材只回库一次）
    # ─────────────────────────────────────────────
    def register_return(
        self,
        equipment_id: int,
        ceremony_id: int | None = None,
    ) -> tuple[dict[str, Any], bool]:
        """登记器材回库结果，返回（归还记录, 是否复用既有结果）。

        再次提交（例如前一次没收到响应）不会产生第二份回库，只返回原办理结果。
        """
        with self._lock:
            equipment = self._require_equipment(equipment_id)
            existing = self._returns.get(equipment_id)
            if existing is not None:
                # 重提时若已知场次，补挂到对应交接单，但绝不重复登记回库。
                if ceremony_id is None:
                    ceremony_id = self._resolve_ceremony_for_equipment(equipment_id)
                if ceremony_id is not None and existing.get("ceremony_id") is None:
                    existing["ceremony_id"] = ceremony_id
                return existing, True

            if ceremony_id is None:
                ceremony_id = self._resolve_ceremony_for_equipment(equipment_id)

            self._return_seq += 1
            record: dict[str, Any] = {
                "id": self._return_seq,
                "equipment_id": equipment_id,
                "器材名称": str(equipment.get("器材名称", "")),
                "规格型号": str(equipment.get("规格型号", "")),
                "ceremony_id": ceremony_id,
                "status": "已回库",
                "registered_at": self._now(),
                "adjudication": None,
                "adjudicated_at": None,
                "handover_id": None,
            }

            if ceremony_id is not None:
                order = self._find_order_by_ceremony(ceremony_id)
                if (
                    order is not None
                    and order["status"] == ORDER_IN_PROGRESS
                    and equipment_id in self._required_ids(order)
                ):
                    record["handover_id"] = order["id"]
                    record["adjudication"] = DECISION_INCLUDE
                    record["adjudicated_at"] = self._now()

            self._returns[equipment_id] = record
            return record, False

    def list_returns(
        self,
        ceremony_id: int | None = None,
        equipment_id: int | None = None,
    ) -> list[dict[str, Any]]:
        """查询归还结果，可按仪式场次或器材过滤，场次之间互不串账。"""
        with self._lock:
            records = list(self._returns.values())
            if ceremony_id is not None:
                records = [r for r in records if r.get("ceremony_id") == ceremony_id]
            if equipment_id is not None:
                records = [r for r in records if r["equipment_id"] == equipment_id]
            return records

    def pending_adjudications(self, ceremony_id: int) -> list[dict[str, Any]]:
        """正式收尾前，列出本场尚未裁定计入还是补交的回库记录。"""
        with self._lock:
            order = self._find_order_by_ceremony(ceremony_id)
            if order is None:
                return []
            required = set(self._required_ids(order))
            return [
                record
                for record in self._returns.values()
                if record["equipment_id"] in required and record.get("adjudication") is None
            ]

    # ─────────────────────────────────────────────
    # 冲突裁定：归还确认与收尾交接并发时，定清计入本次还是留待补交
    # ─────────────────────────────────────────────
    def adjudicate_return(
        self,
        ceremony_id: int,
        equipment_id: int,
        decision: str,
    ) -> dict[str, Any]:
        """把一件已回库器材裁定为「计入本次」或「留待补交」。"""
        with self._lock:
            if decision not in (DECISION_INCLUDE, DECISION_DEFER):
                raise ValueError(f"裁定口径「{decision}」无效，仅支持：{DECISION_INCLUDE}、{DECISION_DEFER}")
            order = self._find_order_by_ceremony(ceremony_id)
            if order is None:
                raise ValueError(f"仪式单 {ceremony_id} 尚未打开物资收尾交接，无法裁定归还结果")
            if order["status"] != ORDER_IN_PROGRESS:
                raise ValueError("交接已结束，不能再变更归还裁定")
            record = self._returns.get(equipment_id)
            if record is None:
                raise ValueError(
                    f"器材 {equipment_id} 尚无回库记录，请先通过「确认归还」办理回库"
                )

            if decision == DECISION_INCLUDE:
                if equipment_id not in self._required_ids(order):
                    raise ValueError(
                        f"器材 {equipment_id} 不在本场物资清单内，不能计入本次；"
                        "请从原交接单查缺项并办理补交"
                    )
            record["ceremony_id"] = ceremony_id
            record["handover_id"] = order["id"]
            record["adjudication"] = decision
            record["adjudicated_at"] = self._now()

            if decision == DECISION_DEFER:
                self._create_supplement(
                    order=order,
                    equipment_id=equipment_id,
                    reason="归还裁定留待补交",
                    return_id=record["id"],
                )
            else:
                # 改判计入本次时，撤回此前为它登记的待补交项。
                for supplement in self._supplements.values():
                    if (
                        supplement["handover_id"] == order["id"]
                        and supplement["equipment_id"] == equipment_id
                        and supplement["status"] == SUPPLEMENT_PENDING
                    ):
                        supplement["status"] = SUPPLEMENT_DONE
                        supplement["reason"] += "（已改判计入本次）"
            return record

    # ─────────────────────────────────────────────
    # 补交登记与完成
    # ─────────────────────────────────────────────
    def _create_supplement(
        self,
        order: dict[str, Any],
        equipment_id: int,
        reason: str,
        return_id: int | None = None,
    ) -> dict[str, Any]:
        # 同一交接单下同一件器材只保留一条未完成补交，保证重复办理幂等。
        for supplement in self._supplements.values():
            if (
                supplement["handover_id"] == order["id"]
                and supplement["equipment_id"] == equipment_id
                and supplement["status"] == SUPPLEMENT_PENDING
            ):
                return supplement

        equipment = self._require_equipment(equipment_id)
        self._supplement_seq += 1
        supplement = {
            "id": self._supplement_seq,
            "handover_id": order["id"],
            "ceremony_id": int(order["ceremony_id"]),
            "session_no": order["session_no"],
            "equipment_id": equipment_id,
            "器材名称": str(equipment.get("器材名称", "")),
            "规格型号": str(equipment.get("规格型号", "")),
            "status": SUPPLEMENT_PENDING,
            "reason": reason,
            "return_id": return_id,
            "created_at": self._now(),
            "completed_at": None,
        }
        self._supplements[supplement["id"]] = supplement
        return supplement

    def register_supplement(
        self,
        ceremony_id: int,
        equipment_id: int,
        reason: str = "",
    ) -> dict[str, Any]:
        """从原交接单查缺项后办理补交；重复办理同一件器材返回原补交单。"""
        with self._lock:
            self._require_ceremony(ceremony_id)
            self._require_equipment(equipment_id)
            order = self._find_order_by_ceremony(ceremony_id)
            if order is None:
                raise ValueError(f"仪式单 {ceremony_id} 尚未打开物资收尾交接，无法办理补交")
            if order["status"] != ORDER_IN_PROGRESS:
                raise ValueError("交接已结束，补交请在新场次交接单中办理")
            record = self._returns.get(equipment_id)
            return_id = record["id"] if record is not None else None
            return self._create_supplement(
                order=order,
                equipment_id=equipment_id,
                reason=reason or "交接缺项办理补交",
                return_id=return_id,
            )

    def complete_supplement(self, supplement_id: int) -> dict[str, Any]:
        """确认补交实物已到位。"""
        with self._lock:
            supplement = self._supplements.get(supplement_id)
            if supplement is None:
                raise ValueError(f"补交单 {supplement_id} 不存在")
            supplement["status"] = SUPPLEMENT_DONE
            supplement["completed_at"] = self._now()
            record = self._returns.get(supplement["equipment_id"])
            if record is not None and record.get("adjudication") is None:
                record["adjudication"] = DECISION_DEFER
                record["adjudicated_at"] = self._now()
            return supplement

    def list_supplements(
        self,
        ceremony_id: int | None = None,
        handover_id: int | None = None,
        status: str | None = None,
    ) -> list[dict[str, Any]]:
        """查询补交记录，可按场次/交接单/状态过滤。"""
        with self._lock:
            supplements = list(self._supplements.values())
            if ceremony_id is not None:
                supplements = [s for s in supplements if s["ceremony_id"] == ceremony_id]
            if handover_id is not None:
                supplements = [s for s in supplements if s["handover_id"] == handover_id]
            if status is not None:
                supplements = [s for s in supplements if s["status"] == status]
            return supplements

    def outstanding(self, ceremony_id: int) -> list[dict[str, Any]]:
        """核对本场尚需补交的实物（含进行中交接单尚未登记补交的缺项）。"""
        with self._lock:
            order = self._find_order_by_ceremony(ceremony_id)
            if order is None:
                return []
            result = [
                dict(s)
                for s in self._supplements.values()
                if s["ceremony_id"] == ceremony_id and s["status"] == SUPPLEMENT_PENDING
            ]
            if order["status"] == ORDER_IN_PROGRESS:
                covered = {s["equipment_id"] for s in result}
                accounted = {
                    s["equipment_id"]
                    for s in self._supplements.values()
                    if s["ceremony_id"] == ceremony_id
                }
                returned = {
                    eq_id
                    for eq_id, record in self._returns.items()
                    if record.get("adjudication") == DECISION_INCLUDE
                }
                for item in order["required_equipment"]:
                    eq_id = item["equipment_id"]
                    # 已登记（含已完成）补交或已计入本次的器材都不再算缺项
                    if eq_id not in covered and eq_id not in accounted and eq_id not in returned:
                        result.append({
                            "id": None,
                            "handover_id": order["id"],
                            "ceremony_id": ceremony_id,
                            "session_no": order["session_no"],
                            "equipment_id": eq_id,
                            "器材名称": item["器材名称"],
                            "规格型号": item["规格型号"],
                            "status": SUPPLEMENT_PENDING,
                            "reason": "未回库且未登记补交",
                            "return_id": None,
                            "created_at": None,
                            "completed_at": None,
                        })
            return result

    # ─────────────────────────────────────────────
    # 正式收尾：结束本次交接
    # ─────────────────────────────────────────────
    def complete_handover(self, ceremony_id: int) -> dict[str, Any]:
        """结束本场物资交接；重复结束返回同一份收尾结果。"""
        with self._lock:
            order = self._find_order_by_ceremony(ceremony_id)
            if order is None:
                raise ValueError(f"仪式单 {ceremony_id} 尚未打开物资收尾交接，无法结束")
            if order["status"] == ORDER_CLOSED:
                return order

            # 收尾瞬间仍未裁定的在途回库：在清单内的自动计入本次，其余保持待裁定。
            for eq_id in self._required_ids(order):
                record = self._returns.get(eq_id)
                if record is not None and record.get("adjudication") is None:
                    record["ceremony_id"] = ceremony_id
                    record["handover_id"] = order["id"]
                    record["adjudication"] = DECISION_INCLUDE
                    record["adjudicated_at"] = self._now()

            included = [
                self._returns[eq_id]
                for eq_id in self._required_ids(order)
                if eq_id in self._returns
                and self._returns[eq_id].get("adjudication") == DECISION_INCLUDE
            ]
            deferred_returns = [
                record
                for record in self._returns.values()
                if record.get("handover_id") == order["id"]
                and record.get("adjudication") == DECISION_DEFER
            ]

            # 清单内仍未回库的器材，自动落成待补交缺项，接手人可直接核对。
            auto_supplements: list[dict[str, Any]] = []
            for item in order["required_equipment"]:
                eq_id = item["equipment_id"]
                already_registered = any(
                    s["ceremony_id"] == ceremony_id and s["equipment_id"] == eq_id
                    for s in self._supplements.values()
                )
                is_included = eq_id in self._returns and \
                    self._returns[eq_id].get("adjudication") == DECISION_INCLUDE
                # 已登记过补交（含已完成）或已计入本次的器材不重复登记
                if not already_registered and not is_included:
                    auto_supplements.append(self._create_supplement(
                        order=order,
                        equipment_id=eq_id,
                        reason="正式收尾缺项自动登记",
                    ))

            pending_supplements = self.list_supplements(
                ceremony_id=ceremony_id, status=SUPPLEMENT_PENDING)
            order["status"] = ORDER_CLOSED
            order["closed_at"] = self._now()
            order["result_summary"] = {
                "required_count": len(order["required_equipment"]),
                "included_count": len(included),
                "deferred_return_count": len(deferred_returns),
                "pending_supplement_count": len(pending_supplements),
                "auto_supplement_count": len(auto_supplements),
            }
            return order


# 单例：器材服务与仪式服务共用同一份办理结果。
handover_service = HandoverService()
