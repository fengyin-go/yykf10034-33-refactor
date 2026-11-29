/** 纯前端数据层的公共类型：与全栈版后端返回的结构保持一致，换回后端时页面不用改。 */

export type EntryRow = {
  id: number
  status: string
  pending: boolean
  abnormal: boolean
  [field: string]: string | number | boolean
}

export type ModuleMeta = {
  key: string
  name: string
  entity: string
  desc: string
  fields: string[]
  statuses: string[]
  actions: string[]
  actionTargets: Record<string, string>
  metrics: string[]
}

export type PageResult = {
  items: EntryRow[]
  total: number
  page: number
  size: number
}

export type ActionResult = {
  ok: boolean
  message: string
}

export type OverviewResult = {
  cards: { label: string; value: number }[]
  modules: { name: string; created: number; pending: number; abnormal: number }[]
}

/** 物资收尾交接单：按仪式场次隔离，一场一张、重复打开复用原单。 */
export type HandoverOrder = {
  id: number
  ceremony_id: number
  ceremony_name: string
  session_no: string
  status: '进行中' | '已结束'
  required_equipment: { equipment_id: number; 器材名称: string; 规格型号: string }[]
  opened_at: string
  closed_at: string | null
  result_summary: {
    required_count: number
    included_count: number
    deferred_return_count: number
    pending_supplement_count: number
    auto_supplement_count: number
  } | null
}

/** 器材归还办理结果：同一器材只登记一次，重复提交复用原结果。 */
export type ReturnRecord = {
  id: number
  equipment_id: number
  器材名称: string
  规格型号: string
  ceremony_id: number | null
  status: string
  registered_at: string
  adjudication: '计入本次' | '留待补交' | null
  adjudicated_at: string | null
  handover_id: number | null
}

/** 补交登记：从原交接单查缺项后办理，按场次分开查询。 */
export type SupplementRecord = {
  id: number | null
  handover_id: number
  ceremony_id: number
  session_no: string
  equipment_id: number
  器材名称: string
  规格型号: string
  status: '待补交' | '已补交'
  reason: string
  return_id: number | null
  created_at: string | null
  completed_at: string | null
}

export type HandoverListResult<T> = { ok: boolean; items: T[]; total: number }

