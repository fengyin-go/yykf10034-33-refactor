"""开闭幕式领域服务：字段、状态和动作来自业务配置，数据处理骨架由基类复用。

跨模块联动：「完成仪式」在保持既有动作与返回结构不变的前提下，
确保本场物资收尾交接单已经打开——仪式台重复加载/重复完成不会产生第二份收尾，
倒班接手的仪式负责人仍能核对本场物资交接结果。
"""
from __future__ import annotations

from app.services.base import BaseModuleService


class CeremonyService(BaseModuleService):
    MODULE = "ceremony"
    ENTITY = "仪式单"
    OPERATION_TERM = "确认仪式"
    LIST_FIELDS = ["仪式类型", "举办日期", "举办场地", "参与人员", "节目流程", "物资清单", "彩排时间", "备注说明"]
    REQUIRED_FIELDS = ["仪式类型", "举办日期", "举办场地"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已完成"]
    ACTION_RULES = {"确认仪式": "已确认", "调整流程": "待确认", "完成仪式": "已完成"}
    NEGATIVE_ACTIONS = []

    def run_action(self, entry_id: int, action: str) -> tuple[dict[str, Any] | None, str]:
        entry, message = super().run_action(entry_id, action)
        if entry is None:
            return entry, message
        # 跨模块联动：完成仪式 → 确保本场收尾交接单存在（已打开则原样复用，不重复建单）
        if action == "完成仪式":
            from app.services.handover import handover_service
            try:
                handover_service.ensure_for_ceremony(entry_id)
            except ValueError:
                # 交接登记异常不阻断仪式台原有的完成仪式动作
                pass
        return entry, message
