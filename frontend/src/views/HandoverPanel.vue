<template>
  <details class="cross-panel handover-panel" data-testid="handover-panel" open>
    <summary>仪式物资收尾交接（按场次隔离 · 办理结果幂等）</summary>

    <p v-if="errorMessage" class="error-text" data-testid="handover-error">{{ errorMessage }}</p>

    <!-- 选择场次与本场器材 -->
    <form class="handover-form" @submit.prevent="openCurrent">
      <label class="filter-item">
        <span>仪式场次</span>
        <select v-model.number="ceremonyId" data-testid="handover-ceremony">
          <option v-for="c in ceremonies" :key="c.id" :value="Number(c.id)">
            #{{ c.id }} {{ c.仪式类型 }}（{{ c.举办日期 }}）
          </option>
        </select>
      </label>
      <label class="filter-item">
        <span>本场器材</span>
        <select v-model.number="equipmentId" data-testid="handover-equipment">
          <option v-for="e in equipments" :key="e.id" :value="Number(e.id)">
            #{{ e.id }} {{ e.器材名称 }} / {{ e.规格型号 }}
          </option>
        </select>
      </label>
      <div class="handover-actions">
        <button class="btn primary" type="submit" :disabled="busy" data-testid="handover-open">
          打开/重新打开交接
        </button>
        <button class="btn" type="button" :disabled="busy" data-testid="handover-load" @click="loadAll">
          刷新交接结果
        </button>
      </div>
    </form>

    <!-- 当前场次交接单 -->
    <section v-if="order" class="handover-section" data-testid="handover-order">
      <header class="handover-head">
        <strong>交接单 #{{ order.id }} · {{ order.ceremony_name }}</strong>
        <span :class="['status-tag', order.status === '已结束' ? 'tag-closed' : 'tag-open']">
          {{ order.status }}
        </span>
      </header>
      <p class="handover-meta">
        场次号：{{ order.session_no }} ｜ 打开：{{ order.opened_at }}
        <template v-if="order.closed_at"> ｜ 收尾：{{ order.closed_at }}</template>
      </p>
      <table class="data-table">
        <thead>
          <tr><th>器材ID</th><th>器材名称</th><th>规格型号</th><th>回库/裁定</th><th>操作</th></tr>
        </thead>
        <tbody>
          <tr v-for="item in order.required_equipment" :key="item.equipment_id">
            <td>{{ item.equipment_id }}</td>
            <td>{{ item.器材名称 }}</td>
            <td>{{ item.规格型号 }}</td>
            <td>{{ adjudicationText(item.equipment_id) }}</td>
            <td class="row-actions">
              <button
                class="link"
                type="button"
                :disabled="busy || order.status === '已结束'"
                data-testid="handover-return"
                @click="doRegisterReturn(item.equipment_id)"
              >
                登记回库
              </button>
              <button
                class="link"
                type="button"
                :disabled="busy || order.status === '已结束'"
                @click="doAdjudicate(item.equipment_id, '计入本次')"
              >
                计入本次
              </button>
              <button
                class="link"
                type="button"
                :disabled="busy || order.status === '已结束'"
                @click="doAdjudicate(item.equipment_id, '留待补交')"
              >
                留待补交
              </button>
              <button
                class="link"
                type="button"
                :disabled="busy || order.status === '已结束'"
                @click="doRegisterSupplement(item.equipment_id)"
              >
                办理补交
              </button>
            </td>
          </tr>
        </tbody>
      </table>
      <div class="handover-actions">
        <button
          class="btn primary"
          type="button"
          :disabled="busy || order.status === '已结束'"
          data-testid="handover-complete"
          @click="doComplete"
        >
          正式结束本次交接
        </button>
      </div>
      <p v-if="order.result_summary" class="handover-meta" data-testid="handover-summary">
        应收 {{ order.result_summary.required_count }} 件 ｜
        计入本次 {{ order.result_summary.included_count }} 件 ｜
        留待补交回库 {{ order.result_summary.deferred_return_count }} 件 ｜
        待补交 {{ order.result_summary.pending_supplement_count }} 件
      </p>
    </section>

    <!-- 尚需补交实物 -->
    <section class="handover-section" data-testid="handover-outstanding">
      <h4>尚需补交核对（{{ outstanding.length }}）</h4>
      <table v-if="outstanding.length" class="data-table">
        <thead>
          <tr><th>补交单</th><th>器材</th><th>规格型号</th><th>原因</th><th>操作</th></tr>
        </thead>
        <tbody>
          <tr v-for="s in outstanding" :key="`${s.handover_id}-${s.equipment_id}`">
            <td>{{ s.id ?? '待登记' }}</td>
            <td>{{ s.器材名称 }}</td>
            <td>{{ s.规格型号 }}</td>
            <td>{{ s.reason }}</td>
            <td class="row-actions">
              <button
                v-if="s.id !== null"
                class="link"
                type="button"
                :disabled="busy"
                @click="doCompleteSupplement(s.id)"
              >
                确认补交到位
              </button>
              <button
                v-else
                class="link"
                type="button"
                :disabled="busy"
                @click="doRegisterSupplement(s.equipment_id)"
              >
                登记补交
              </button>
            </td>
          </tr>
        </tbody>
      </table>
      <p v-else class="handover-meta">本场无待补交实物。</p>
    </section>

    <!-- 本场归还与补交记录（不同场次分开查） -->
    <section class="handover-section">
      <h4>本场办理记录</h4>
      <ul class="handover-records">
        <li v-for="r in returns" :key="`ret-${r.id}`">
          回库 #{{ r.id }}：{{ r.器材名称 }}/{{ r.规格型号 }}
          （{{ r.registered_at }}，裁定：{{ r.adjudication ?? '待裁定' }}）
        </li>
        <li v-for="s in supplements" :key="`sup-${s.id}`">
          补交 #{{ s.id }}：{{ s.器材名称 }}/{{ s.规格型号 }}
          （{{ s.status }}，{{ s.reason }}）
        </li>
        <li v-if="!returns.length && !supplements.length" class="handover-meta">暂无办理记录。</li>
      </ul>
    </section>
  </details>
</template>

<script setup lang="ts">
import { onMounted, ref } from 'vue'

import {
  adjudicateReturn,
  completeHandover,
  completeSupplement,
  listEntries,
  listHandoverOrders,
  listOutstanding,
  listReturns,
  listSupplements,
  openHandover,
  registerReturn,
  registerSupplement,
} from '@/api/backend-service'
import type {
  EntryRow,
  HandoverOrder,
  ReturnRecord,
  SupplementRecord,
} from '@/data/types'

const ceremonies = ref<EntryRow[]>([])
const equipments = ref<EntryRow[]>([])
const ceremonyId = ref<number>(0)
const equipmentId = ref<number>(0)

const order = ref<HandoverOrder | null>(null)
const returns = ref<ReturnRecord[]>([])
const supplements = ref<SupplementRecord[]>([])
const outstanding = ref<SupplementRecord[]>([])
const busy = ref(false)
const errorMessage = ref('')

function fail(error: unknown) {
  errorMessage.value = error instanceof Error ? error.message : '交接操作失败'
}

async function loadOptions() {
  const [ceremonyPage, equipmentPage] = await Promise.all([
    listEntries('ceremony', {}),
    listEntries('equipment', {}),
  ])
  ceremonies.value = ceremonyPage.items
  equipments.value = equipmentPage.items
  if (!ceremonyId.value && ceremonies.value.length) {
    ceremonyId.value = Number(ceremonies.value[0].id)
  }
  if (!equipmentId.value && equipments.value.length) {
    equipmentId.value = Number(equipments.value[0].id)
  }
}

async function loadAll() {
  if (!ceremonyId.value) return
  errorMessage.value = ''
  try {
    const [orderPage, returnPage, supplementPage, outstandingPage] = await Promise.all([
      listHandoverOrders(ceremonyId.value),
      listReturns(ceremonyId.value),
      listSupplements(ceremonyId.value),
      listOutstanding(ceremonyId.value),
    ])
    order.value = orderPage.items[0] ?? null
    returns.value = returnPage.items
    supplements.value = supplementPage.items
    outstanding.value = outstandingPage.items
  } catch (error) {
    fail(error)
  }
}

async function openCurrent() {
  busy.value = true
  errorMessage.value = ''
  try {
    const result = await openHandover(ceremonyId.value, [equipmentId.value])
    order.value = result.order
    await loadAll()
  } catch (error) {
    fail(error)
  } finally {
    busy.value = false
  }
}

async function doRegisterReturn(equipment: number) {
  busy.value = true
  errorMessage.value = ''
  try {
    await registerReturn(equipment, ceremonyId.value)
    await loadAll()
  } catch (error) {
    fail(error)
  } finally {
    busy.value = false
  }
}

async function doAdjudicate(
  equipment: number,
  decision: '计入本次' | '留待补交',
) {
  busy.value = true
  errorMessage.value = ''
  try {
    await adjudicateReturn(ceremonyId.value, equipment, decision)
    await loadAll()
  } catch (error) {
    fail(error)
  } finally {
    busy.value = false
  }
}

async function doRegisterSupplement(equipment: number) {
  busy.value = true
  errorMessage.value = ''
  try {
    await registerSupplement(ceremonyId.value, equipment)
    await loadAll()
  } catch (error) {
    fail(error)
  } finally {
    busy.value = false
  }
}

async function doCompleteSupplement(supplementId: number) {
  busy.value = true
  errorMessage.value = ''
  try {
    await completeSupplement(supplementId)
    await loadAll()
  } catch (error) {
    fail(error)
  } finally {
    busy.value = false
  }
}

async function doComplete() {
  busy.value = true
  errorMessage.value = ''
  try {
    const result = await completeHandover(ceremonyId.value)
    order.value = result.order
    await loadAll()
  } catch (error) {
    fail(error)
  } finally {
    busy.value = false
  }
}

function adjudicationText(equipment: number): string {
  const record = returns.value.find((r) => r.equipment_id === equipment)
  if (!record) return '未回库'
  return record.adjudication ?? '待裁定'
}

onMounted(async () => {
  try {
    await loadOptions()
    await loadAll()
  } catch (error) {
    fail(error)
  }
})
</script>

<style scoped>
.handover-panel {
  border-color: var(--brand);
}
.handover-form {
  display: flex;
  flex-wrap: wrap;
  gap: 12px;
  align-items: flex-end;
  margin: 10px 0;
}
.handover-actions {
  display: flex;
  gap: 8px;
  margin: 8px 0;
}
.handover-section {
  margin-top: 12px;
  padding-top: 8px;
  border-top: 1px dashed var(--border);
}
.handover-head {
  display: flex;
  align-items: center;
  gap: 10px;
}
.handover-meta {
  font-size: 12px;
  color: #666;
  margin: 6px 0;
}
.status-tag {
  font-size: 12px;
  padding: 2px 8px;
  border-radius: 10px;
}
.tag-open {
  background: #e8f3ff;
  color: var(--brand);
}
.tag-closed {
  background: #eee;
  color: #666;
}
.handover-records {
  font-size: 12px;
  color: #444;
  padding-left: 18px;
  margin: 6px 0;
}
.handover-records li {
  margin: 4px 0;
}
</style>
