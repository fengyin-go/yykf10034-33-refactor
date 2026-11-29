"""器材归还 × 仪式物资收尾交接的领域测试。

覆盖重构叙述中的全部场景：
  1. 共用办理结果：同一话筒只回库一次，无响应重提取回原结果；
  2. 仪式倒班核对：完成仪式保证交接单存在，重复加载不产生第二份收尾；
  3. 交接按场次隔离：必须查到对应器材与仪式，晚场同规格话筒B不计入；
  4. 并发冲突裁定：交接打开后才回库的话筒A，可定清计入本次或留待补交；
  5. 无响应重开：先归还后打开交接，原归还结果仍可查并自动补挂；
  6. 接手结束交接并核对尚需补交的实物；
  7. 不同场次领用/归还记录分开查；
  8. 确认归还/完成仪式的既有动作与返回字段保持不变。
"""
from __future__ import annotations

import threading

import pytest

from app.services import service_for
from app.services.handover import (
    DECISION_DEFER,
    DECISION_INCLUDE,
    ORDER_CLOSED,
    ORDER_IN_PROGRESS,
    SUPPLEMENT_DONE,
    SUPPLEMENT_PENDING,
    handover_service,
)
from app.store import store

# 种子数据里为本次场景准备的固定记录
OPENING_CEREMONY_ID = 4      # 2026全国篮球锦标赛 开幕式（本场交接）
EVENING_CEREMONY_ID = 10     # 晚场闭幕式（话筒B场次）
MIC_A_ID = 10                # 话筒 MIC-A-01
MIC_B_ID = 11                # 话筒 MIC-B-02，同规格不同场次


@pytest.fixture(autouse=True)
def isolate_handover():
    """每个用例从干净的交接状态开始，并在用例后复位器材/仪式状态。"""
    handover_service.reset()
    equipment_states = {
        row["id"]: (row.get("status"), row.get("pending"), row.get("归还状态"))
        for row in store.rows("equipment")
    }
    ceremony_states = {
        row["id"]: (row.get("status"), row.get("pending"))
        for row in store.rows("ceremony")
    }
    yield
    handover_service.reset()
    for row in store.rows("equipment"):
        state = equipment_states.get(row["id"])
        if state is not None:
            row["status"], row["pending"], row["归还状态"] = state
    for row in store.rows("ceremony"):
        state = ceremony_states.get(row["id"])
        if state is not None:
            row["status"], row["pending"] = state


# ─────────────────────────────────────────────
# 场景一：既有动作与返回结构不变
# ─────────────────────────────────────────────
class TestExistingBehaviorUnchanged:
    def test_confirm_return_keeps_original_contract(self):
        equipment_service = service_for("equipment")
        entry, message = equipment_service.run_action(MIC_A_ID, "确认归还")

        assert entry is not None
        assert entry["status"] == "已归还"
        assert entry["pending"] is False
        # 原动作语义与消息前缀保持不变
        assert message.startswith("器材已确认归还")

    def test_complete_ceremony_keeps_original_contract(self):
        ceremony_service = service_for("ceremony")
        entry, message = ceremony_service.run_action(OPENING_CEREMONY_ID, "完成仪式")

        assert entry is not None
        assert entry["status"] == "已完成"
        assert entry["pending"] is False
        assert message == "仪式单已完成仪式"

    def test_action_endpoint_shape_unchanged(self):
        """资源路由动作接口仍返回 {ok, message, entry}。"""
        from app.routers import resource
        from app.schemas import ActionPayload

        result = resource.run_action(
            "equipment", MIC_B_ID, ActionPayload(action="确认归还"))
        assert result.ok is True
        assert result.message.startswith("器材已确认归还")
        assert result.entry is not None
        assert result.entry["status"] == "已归还"


# ─────────────────────────────────────────────
# 场景二：同一话筒只登记一次回库，无响应重提取回原结果
# ─────────────────────────────────────────────
class TestReturnIdempotency:
    def test_same_microphone_registered_once(self):
        first, reused_first = handover_service.register_return(MIC_A_ID)
        second, reused_second = handover_service.register_return(MIC_A_ID)

        assert reused_first is False
        assert reused_second is True
        assert first["id"] == second["id"]
        assert first["registered_at"] == second["registered_at"]
        # 归还结果里始终只有一条话筒A
        records = handover_service.list_returns(equipment_id=MIC_A_ID)
        assert len(records) == 1
        assert records[0]["status"] == "已回库"

    def test_confirm_return_retry_keeps_single_return(self):
        equipment_service = service_for("equipment")
        equipment_service.run_action(MIC_A_ID, "确认归还")
        # 模拟前一次没收到响应，重新打开原动作再提交一次
        equipment_service.run_action(MIC_A_ID, "确认归还")

        records = handover_service.list_returns(equipment_id=MIC_A_ID)
        assert len(records) == 1

    def test_concurrent_returns_register_once(self):
        results: list[tuple[dict, bool]] = []

        def worker():
            results.append(handover_service.register_return(MIC_A_ID))

        threads = [threading.Thread(target=worker) for _ in range(8)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        assert len(results) == 8
        record_ids = {item[0]["id"] for item in results}
        assert record_ids == {1}
        assert sum(1 for _, reused in results if reused) == 7


# ─────────────────────────────────────────────
# 场景三：完成仪式确保交接单存在，重复加载不产生第二份收尾
# ─────────────────────────────────────────────
class TestCeremonyHandoverLifecycle:
    def test_complete_ceremony_opens_handover_once(self):
        ceremony_service = service_for("ceremony")
        ceremony_service.run_action(OPENING_CEREMONY_ID, "完成仪式")
        ceremony_service.run_action(OPENING_CEREMONY_ID, "完成仪式")

        orders = handover_service.list_orders(ceremony_id=OPENING_CEREMONY_ID)
        assert len(orders) == 1
        assert orders[0]["status"] == ORDER_IN_PROGRESS

    def test_open_handover_requires_real_ceremony_and_equipment(self):
        with pytest.raises(ValueError):
            handover_service.open_handover(9999, [MIC_A_ID])
        with pytest.raises(ValueError):
            handover_service.open_handover(OPENING_CEREMONY_ID, [8888])

    def test_reopen_returns_same_order(self):
        first = handover_service.open_handover(OPENING_CEREMONY_ID, [MIC_A_ID])
        second = handover_service.open_handover(OPENING_CEREMONY_ID, [MIC_A_ID])
        assert first["id"] == second["id"]
        assert len(handover_service.list_orders()) == 1

    def test_shift_leader_can_review_handover_result(self):
        """倒班接手的仪式负责人能核对本场物资交接结果。"""
        handover_service.open_handover(OPENING_CEREMONY_ID, [MIC_A_ID])
        handover_service.register_return(MIC_A_ID, OPENING_CEREMONY_ID)
        order = handover_service.complete_handover(OPENING_CEREMONY_ID)

        assert order["status"] == ORDER_CLOSED
        assert order["result_summary"]["required_count"] == 1
        assert order["result_summary"]["included_count"] == 1
        # 倒班后重新查询仍能拿到同一份交接结果
        reloaded = handover_service.list_orders(ceremony_id=OPENING_CEREMONY_ID)
        assert len(reloaded) == 1
        assert reloaded[0]["id"] == order["id"]


# ─────────────────────────────────────────────
# 场景四：仪式主管先开交接，话筒A随后回库（响应不到仪式台）的冲突处理
# ─────────────────────────────────────────────
class TestReturnHandoverConflict:
    def test_return_after_open_is_adjudicated_include(self):
        order = handover_service.open_handover(OPENING_CEREMONY_ID, [MIC_A_ID])
        # 正式收尾前，A完成回库
        record, reused = handover_service.register_return(MIC_A_ID, OPENING_CEREMONY_ID)
        assert reused is False
        # 在清单内的在途回库默认计入本次，且已挂到本场交接单
        assert record["adjudication"] == DECISION_INCLUDE
        assert record["handover_id"] == order["id"]
        assert handover_service.pending_adjudications(OPENING_CEREMONY_ID) == []

    def test_return_can_be_deferred_to_supplement(self):
        handover_service.open_handover(OPENING_CEREMONY_ID, [MIC_A_ID])
        handover_service.register_return(MIC_A_ID, OPENING_CEREMONY_ID)

        record = handover_service.adjudicate_return(
            OPENING_CEREMONY_ID, MIC_A_ID, DECISION_DEFER)
        assert record["adjudication"] == DECISION_DEFER

        outstanding = handover_service.outstanding(OPENING_CEREMONY_ID)
        assert len(outstanding) == 1
        assert outstanding[0]["equipment_id"] == MIC_A_ID
        assert outstanding[0]["status"] == SUPPLEMENT_PENDING

    def test_adjudicate_include_back_cancels_pending_supplement(self):
        handover_service.open_handover(OPENING_CEREMONY_ID, [MIC_A_ID])
        handover_service.register_return(MIC_A_ID, OPENING_CEREMONY_ID)
        handover_service.adjudicate_return(OPENING_CEREMONY_ID, MIC_A_ID, DECISION_DEFER)
        handover_service.adjudicate_return(OPENING_CEREMONY_ID, MIC_A_ID, DECISION_INCLUDE)

        pending = handover_service.list_supplements(
            ceremony_id=OPENING_CEREMONY_ID, status=SUPPLEMENT_PENDING)
        assert pending == []
        outstanding = handover_service.outstanding(OPENING_CEREMONY_ID)
        assert outstanding == []

    def test_equipment_outside_cannot_be_included(self):
        handover_service.open_handover(OPENING_CEREMONY_ID, [MIC_A_ID])
        handover_service.register_return(MIC_B_ID, EVENING_CEREMONY_ID)
        with pytest.raises(ValueError):
            handover_service.adjudicate_return(
                OPENING_CEREMONY_ID, MIC_B_ID, DECISION_INCLUDE)

    def test_cannot_adjudicate_without_return(self):
        handover_service.open_handover(OPENING_CEREMONY_ID, [MIC_A_ID])
        with pytest.raises(ValueError):
            handover_service.adjudicate_return(
                OPENING_CEREMONY_ID, MIC_A_ID, DECISION_INCLUDE)


# ─────────────────────────────────────────────
# 场景五：先归还、后打开交接（响应丢失），原归还结果仍查得到并补挂
# ─────────────────────────────────────────────
class TestReturnBeforeOpen:
    def test_early_return_is_found_and_attached_on_open(self):
        # 交接页打开之前，A已经通过器材台完成回库（响应没交给仪式台）
        record, _ = handover_service.register_return(MIC_A_ID)
        assert record["ceremony_id"] is None
        assert handover_service.list_returns(equipment_id=MIC_A_ID)[0]["id"] == record["id"]

        order = handover_service.open_handover(OPENING_CEREMONY_ID, [MIC_A_ID])
        attached = handover_service.list_returns(equipment_id=MIC_A_ID)[0]
        # 仍是同一份原归还结果，但已补挂到本场交接并计入本次
        assert attached["id"] == record["id"]
        assert attached["ceremony_id"] == OPENING_CEREMONY_ID
        assert attached["handover_id"] == order["id"]
        assert attached["adjudication"] == DECISION_INCLUDE

    def test_missing_item_registered_as_supplement_and_completed(self):
        """A不在本次清单时，从原单查缺项办理补交，补交完成后可结束交接。"""
        handover_service.open_handover(OPENING_CEREMONY_ID, [MIC_A_ID])
        # A尚未回库：先登记补交
        supplement = handover_service.register_supplement(
            OPENING_CEREMONY_ID, MIC_A_ID, reason="从原交接单查缺项")
        assert supplement["status"] == SUPPLEMENT_PENDING

        # 补交实物到位
        done = handover_service.complete_supplement(supplement["id"])
        assert done["status"] == SUPPLEMENT_DONE

        order = handover_service.complete_handover(OPENING_CEREMONY_ID)
        assert order["status"] == ORDER_CLOSED
        assert handover_service.outstanding(OPENING_CEREMONY_ID) == []

    def test_duplicate_supplement_is_idempotent(self):
        handover_service.open_handover(OPENING_CEREMONY_ID, [MIC_A_ID])
        first = handover_service.register_supplement(OPENING_CEREMONY_ID, MIC_A_ID)
        second = handover_service.register_supplement(OPENING_CEREMONY_ID, MIC_A_ID)
        assert first["id"] == second["id"]
        pending = handover_service.list_supplements(
            ceremony_id=OPENING_CEREMONY_ID, status=SUPPLEMENT_PENDING)
        assert len(pending) == 1


# ─────────────────────────────────────────────
# 场景六：晚场同规格话筒B不在本场交接内，场次隔离
# ─────────────────────────────────────────────
class TestSessionIsolation:
    def test_evening_microphone_not_counted_in_opening_handover(self):
        handover_service.open_handover(OPENING_CEREMONY_ID, [MIC_A_ID])
        handover_service.open_handover(EVENING_CEREMONY_ID, [MIC_B_ID])

        # 两场各自完成回库
        handover_service.register_return(MIC_A_ID, OPENING_CEREMONY_ID)
        handover_service.register_return(MIC_B_ID, EVENING_CEREMONY_ID)

        opening = handover_service.complete_handover(OPENING_CEREMONY_ID)
        evening = handover_service.complete_handover(EVENING_CEREMONY_ID)

        assert opening["result_summary"]["required_count"] == 1
        assert opening["result_summary"]["included_count"] == 1
        assert evening["result_summary"]["required_count"] == 1

        opening_returns = handover_service.list_returns(ceremony_id=OPENING_CEREMONY_ID)
        evening_returns = handover_service.list_returns(ceremony_id=EVENING_CEREMONY_ID)
        assert [r["equipment_id"] for r in opening_returns] == [MIC_A_ID]
        assert [r["equipment_id"] for r in evening_returns] == [MIC_B_ID]

    def test_records_of_different_sessions_query_separately(self):
        handover_service.open_handover(OPENING_CEREMONY_ID, [MIC_A_ID], session_no="day")
        handover_service.open_handover(EVENING_CEREMONY_ID, [MIC_B_ID], session_no="night")

        day_orders = handover_service.list_orders(session_no="day")
        night_orders = handover_service.list_orders(session_no="night")
        assert [o["ceremony_id"] for o in day_orders] == [OPENING_CEREMONY_ID]
        assert [o["ceremony_id"] for o in night_orders] == [EVENING_CEREMONY_ID]

    def test_complete_handover_auto_registers_missing_supplement(self):
        """正式收尾时仍未回库的器材自动落成待补交，接手人可核对尚需实物。"""
        handover_service.open_handover(OPENING_CEREMONY_ID, [MIC_A_ID])
        order = handover_service.complete_handover(OPENING_CEREMONY_ID)

        assert order["result_summary"]["pending_supplement_count"] == 1
        outstanding = handover_service.outstanding(OPENING_CEREMONY_ID)
        assert len(outstanding) == 1
        assert outstanding[0]["equipment_id"] == MIC_A_ID

        # 补交到位后核对结果清空
        supplement = handover_service.list_supplements(
            ceremony_id=OPENING_CEREMONY_ID, status=SUPPLEMENT_PENDING)[0]
        handover_service.complete_supplement(supplement["id"])
        assert handover_service.outstanding(OPENING_CEREMONY_ID) == []

    def test_close_is_idempotent(self):
        handover_service.open_handover(OPENING_CEREMONY_ID, [MIC_A_ID])
        first = handover_service.complete_handover(OPENING_CEREMONY_ID)
        second = handover_service.complete_handover(OPENING_CEREMONY_ID)
        assert first["id"] == second["id"]
        assert first["closed_at"] == second["closed_at"]
        assert len(handover_service.list_orders(ceremony_id=OPENING_CEREMONY_ID)) == 1


# ─────────────────────────────────────────────
# 场景七：HTTP 路由联通（直接调用路由处理函数，避免测试环境依赖 httpx）
# ─────────────────────────────────────────────
class TestHandoverRouter:
    def test_routes_registered_ahead_of_dynamic_resource_route(self):
        from app import routers as routers_pkg
        from app.routers import ROUTERS
        from app.routers.handover import router as handover_router

        # 固定前缀交接路由必须先于含 /api/{module} 的通用资源路由注册
        assert ROUTERS[0] is routers_pkg.handover
        paths = {route.path for route in handover_router.routes}
        assert "/api/_handover/orders/open" in paths
        assert "/api/_handover/returns/register" in paths
        assert "/api/_handover/supplements/complete" in paths

    def test_full_flow_over_router(self):
        from fastapi import HTTPException

        from app.routers import handover as handover_router
        from app.routers.handover import (
            AdjudicatePayload,
            CeremonyPayload,
            OpenHandoverPayload,
            ReturnPayload,
        )

        # 打开本场交接（只含话筒A）
        opened = handover_router.open_handover(OpenHandoverPayload(
            ceremony_id=OPENING_CEREMONY_ID, equipment_ids=[MIC_A_ID]))
        assert opened["ok"] is True
        handover_id = opened["order"]["id"]

        # 话筒A回库
        first = handover_router.register_return(ReturnPayload(
            equipment_id=MIC_A_ID, ceremony_id=OPENING_CEREMONY_ID))
        assert first["reused"] is False
        # 无响应重提：复用原结果
        retry = handover_router.register_return(ReturnPayload(
            equipment_id=MIC_A_ID, ceremony_id=OPENING_CEREMONY_ID))
        assert retry["reused"] is True
        assert retry["return_record"]["id"] == first["return_record"]["id"]

        # 晚场话筒B单独开单并归还，不计入本场
        handover_router.open_handover(OpenHandoverPayload(
            ceremony_id=EVENING_CEREMONY_ID, equipment_ids=[MIC_B_ID]))
        handover_router.register_return(ReturnPayload(
            equipment_id=MIC_B_ID, ceremony_id=EVENING_CEREMONY_ID))

        # 裁定口径非法时返回 400
        with pytest.raises(HTTPException) as exc_info:
            handover_router.adjudicate_return(AdjudicatePayload(
                ceremony_id=OPENING_CEREMONY_ID,
                equipment_id=MIC_A_ID,
                decision="随便算",
            ))
        assert exc_info.value.status_code == 400

        # 结束本场交接
        closed = handover_router.complete_handover(
            CeremonyPayload(ceremony_id=OPENING_CEREMONY_ID))
        assert closed["order"]["status"] == ORDER_CLOSED

        # 本场归还记录里只有话筒A
        opening_returns = handover_router.list_returns(
            ceremony_id=OPENING_CEREMONY_ID)
        assert [item["equipment_id"] for item in opening_returns["items"]] == [MIC_A_ID]

        # 本场无需补交
        supplements = handover_router.list_supplements(handover_id=handover_id)
        assert supplements["total"] == 0

        # 尚需补交核对为空
        outstanding = handover_router.outstanding(OPENING_CEREMONY_ID)
        assert outstanding["total"] == 0

    def test_unknown_ceremony_raises_400(self):
        from fastapi import HTTPException

        from app.routers import handover as handover_router
        from app.routers.handover import OpenHandoverPayload

        with pytest.raises(HTTPException) as exc_info:
            handover_router.open_handover(OpenHandoverPayload(
                ceremony_id=9999, equipment_ids=[MIC_A_ID]))
        assert exc_info.value.status_code == 400
