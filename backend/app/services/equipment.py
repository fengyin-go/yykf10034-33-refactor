"""器材管理领域服务：字段、状态和动作来自业务配置，数据处理骨架由基类复用。

跨模块联动：「确认归还」在保持既有动作与返回结构不变的前提下，
把回库办理结果幂等登记到物资收尾交接服务——同一器材只回库一次，
归还后没收到响应时重新打开原动作，取回的仍是同一份办理结果。
"""
from __future__ import annotations

from app.services.base import BaseModuleService


class EquipmentService(BaseModuleService):
    MODULE = "equipment"
    ENTITY = "器材"
    OPERATION_TERM = "领用器材"
    LIST_FIELDS = ["器材名称", "规格型号", "持用数量", "出借数量", "归还状态", "损坏情况", "上次盘点", "备注说明"]
    REQUIRED_FIELDS = ["器材名称", "规格型号", "持用数量"]
    STATUS_ORDER = ["草稿", "可用", "已领用", "已归还"]
    ACTION_RULES = {"领用器材": "已领用", "报损器材": "可用", "确认归还": "已归还"}
    NEGATIVE_ACTIONS = []

    def run_action(self, entry_id: int, action: str) -> tuple[dict[str, Any] | None, str]:
        entry, message = super().run_action(entry_id, action)
        if entry is None:
            return entry, message
        # 跨模块联动：确认归还 → 幂等登记回库结果（重复提交复用原结果，不产生第二份回库）
        if action == "确认归还":
            from app.services.handover import handover_service
            try:
                _, reused = handover_service.register_return(entry_id)
                if reused:
                    message += "（回库结果已登记，复用原办理结果）"
            except ValueError:
                # 交接登记异常不阻断器材台原有的确认归还动作
                pass
        return entry, message
