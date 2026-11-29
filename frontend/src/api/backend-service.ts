import { request } from './client'
import { moduleMeta } from '@/data/modules'
import type {
  ActionResult,
  EntryRow,
  HandoverListResult,
  HandoverOrder,
  OverviewResult,
  PageResult,
  ReturnRecord,
  SupplementRecord,
} from '@/data/types'

export { moduleMeta }

export async function listEntries(
  key: string,
  filters: Record<string, string> = {},
): Promise<PageResult> {
  const query = new URLSearchParams(filters).toString()
  const response = await request(`/api/${key}?${query}`)
  if (!response.ok) throw new Error('业务数据读取失败')
  return await response.json()
}

export async function createEntry(
  key: string,
  values: Record<string, string>,
): Promise<ActionResult> {
  const response = await request(`/api/${key}`, {
    method: 'POST',
    body: JSON.stringify({ values }),
  })
  return await response.json()
}

export async function runAction(
  key: string,
  id: number,
  action: string,
): Promise<ActionResult> {
  const response = await request(`/api/${key}/${id}/actions`, {
    method: 'POST',
    body: JSON.stringify({ action }),
  })
  return await response.json()
}

export async function downloadEntries(
  key: string,
  filters: Record<string, string> = {},
): Promise<void> {
  const query = new URLSearchParams(filters).toString()
  const response = await request(`/api/${key}/export?${query}`)
  if (!response.ok) throw new Error('业务数据导出失败')
  const url = URL.createObjectURL(await response.blob())
  const anchor = document.createElement('a')
  anchor.href = url
  anchor.download = `${key}.csv`
  document.body.appendChild(anchor)
  anchor.click()
  document.body.removeChild(anchor)
  URL.revokeObjectURL(url)
}

export async function loadOverview(): Promise<OverviewResult> {
  const response = await request('/api/overview')
  if (!response.ok) throw new Error('运营概览读取失败')
  return await response.json()
}

export async function fetchCrossModuleSnapshot(): Promise<any> {
  const response = await request('/api/_cross/snapshot')
  if (!response.ok) throw new Error('跨模块快照读取失败')
  return await response.json()
}

export async function executeDataFlow(
  flowName: string,
  params: string | null = null,
): Promise<any> {
  const response = await request('/api/_cross/dataflow', {
    method: 'POST',
    body: JSON.stringify({ action: flowName, remark: params || '' }),
  })
  return await response.json()
}

// ── 仪式物资收尾交接 ─────────────────────────────────────────
const HANDOVER_BASE = '/api/_handover'

async function postHandover<T>(path: string, body: Record<string, unknown>): Promise<T> {
  const response = await request(`${HANDOVER_BASE}${path}`, {
    method: 'POST',
    body: JSON.stringify(body),
  })
  if (!response.ok) {
    const detail = (await response.json().catch(() => ({}))) as { detail?: string }
    throw new Error(detail.detail ?? '交接操作失败')
  }
  return (await response.json()) as T
}

async function getHandover<T>(path: string): Promise<T> {
  const response = await request(`${HANDOVER_BASE}${path}`)
  if (!response.ok) throw new Error('交接数据读取失败')
  return (await response.json()) as T
}

export async function openHandover(
  ceremonyId: number,
  equipmentIds: number[],
  sessionNo?: string,
): Promise<{ ok: boolean; message: string; order: HandoverOrder }> {
  return postHandover('/orders/open', {
    ceremony_id: ceremonyId,
    equipment_ids: equipmentIds,
    session_no: sessionNo ?? null,
  })
}

export async function completeHandover(
  ceremonyId: number,
): Promise<{ ok: boolean; message: string; order: HandoverOrder }> {
  return postHandover('/orders/complete', { ceremony_id: ceremonyId })
}

export async function listHandoverOrders(
  ceremonyId?: number,
  status?: string,
): Promise<HandoverListResult<HandoverOrder>> {
  const query = new URLSearchParams()
  if (ceremonyId !== undefined) query.set('ceremony_id', String(ceremonyId))
  if (status) query.set('status', status)
  return getHandover(`/orders?${query.toString()}`)
}

export async function registerReturn(
  equipmentId: number,
  ceremonyId?: number,
): Promise<{ ok: boolean; message: string; reused: boolean; return_record: ReturnRecord }> {
  return postHandover('/returns/register', {
    equipment_id: equipmentId,
    ceremony_id: ceremonyId ?? null,
  })
}

export async function listReturns(
  ceremonyId?: number,
  equipmentId?: number,
): Promise<HandoverListResult<ReturnRecord>> {
  const query = new URLSearchParams()
  if (ceremonyId !== undefined) query.set('ceremony_id', String(ceremonyId))
  if (equipmentId !== undefined) query.set('equipment_id', String(equipmentId))
  return getHandover(`/returns?${query.toString()}`)
}

export async function adjudicateReturn(
  ceremonyId: number,
  equipmentId: number,
  decision: '计入本次' | '留待补交',
): Promise<{ ok: boolean; message: string; return_record: ReturnRecord }> {
  return postHandover('/returns/adjudicate', {
    ceremony_id: ceremonyId,
    equipment_id: equipmentId,
    decision,
  })
}

export async function registerSupplement(
  ceremonyId: number,
  equipmentId: number,
  reason?: string,
): Promise<{ ok: boolean; message: string; supplement: SupplementRecord }> {
  return postHandover('/supplements/register', {
    ceremony_id: ceremonyId,
    equipment_id: equipmentId,
    reason: reason ?? null,
  })
}

export async function completeSupplement(
  supplementId: number,
): Promise<{ ok: boolean; message: string; supplement: SupplementRecord }> {
  return postHandover('/supplements/complete', { supplement_id: supplementId })
}

export async function listSupplements(
  ceremonyId?: number,
  status?: string,
): Promise<HandoverListResult<SupplementRecord>> {
  const query = new URLSearchParams()
  if (ceremonyId !== undefined) query.set('ceremony_id', String(ceremonyId))
  if (status) query.set('status', status)
  return getHandover(`/supplements?${query.toString()}`)
}

export async function listOutstanding(
  ceremonyId: number,
): Promise<HandoverListResult<SupplementRecord>> {
  return getHandover(`/outstanding?ceremony_id=${ceremonyId}`)
}
