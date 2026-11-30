import { request } from './client'
import { moduleMeta } from '@/data/modules'
import type { ActionResult, EntryRow, OverviewResult, PageResult } from '@/data/types'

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

/* ---------- 质量评估：低分站点批量送审 ---------- */

export type LowScoreStation = {
  station_code: string
  station_name: string
  region: string
  line: string
  score: number
  level: string
  ticket_no: string | null
  submission_status: string
}

export type SubmissionTicket = {
  单号: string
  站点代码: string
  评估轮次: string
  评分: number
  收件方: string
  提醒类型: string
  status: string
  notification_id: number | null
  更正自: string | null
  创建时间: string
  送达时间: string | null
  关闭原因: string | null
}

export type SubmissionSummary = {
  评估轮次: string
  待送审: number
  等审核: number
  已送达: number
  已关闭: number
  与预警发布一致: boolean
  不一致项: string[]
}

export type StationProcessResult = {
  站点代码: string
  单号: string
  status: string
  处理: string
  notification_id?: number
}

async function postJson<T>(path: string, body: unknown): Promise<T> {
  const response = await request(path, {
    method: 'POST',
    body: JSON.stringify(body),
  })
  const payload = await response.json()
  if (!response.ok) throw new Error(payload.detail ?? '操作失败')
  return payload as T
}

export async function fetchLowScoreStations(line = ''): Promise<LowScoreStation[]> {
  const query = line ? `?line=${encodeURIComponent(line)}` : ''
  const response = await request(`/api/cross/quality/low-score-stations${query}`)
  if (!response.ok) throw new Error('低分站点扫描失败')
  return (await response.json()).stations
}

export async function fetchSubmissions(): Promise<SubmissionTicket[]> {
  const response = await request('/api/cross/quality/submissions')
  if (!response.ok) throw new Error('送审凭据读取失败')
  return (await response.json()).submissions
}

export async function prepareSubmissions(
  stationCodes: string[],
): Promise<{ 评估轮次: string; results: StationProcessResult[] }> {
  const payload = await postJson<{ data: { 评估轮次: string; results: StationProcessResult[] } }>(
    '/api/cross/quality/submissions/prepare',
    { station_codes: stationCodes },
  )
  return payload.data
}

export async function submitSubmissions(
  stationCodes: string[],
  ticketNos: string[] = [],
): Promise<{ 评估轮次: string; results: StationProcessResult[] }> {
  const payload = await postJson<{ data: { 评估轮次: string; results: StationProcessResult[] } }>(
    '/api/cross/quality/submissions/submit',
    { station_codes: stationCodes, ticket_nos: ticketNos },
  )
  return payload.data
}

export async function correctStationScore(
  stationCode: string,
  newScore: number,
): Promise<{ message: string; data: { 冲突: boolean; 处理: string } }> {
  const payload = await postJson<{ message: string; data: { 冲突: boolean; 处理: string } }>(
    '/api/cross/quality/submissions/correct',
    { station_code: stationCode, new_score: newScore },
  )
  return { message: payload.message, data: payload.data }
}

export async function closeSubmission(ticketNo: string, reason = ''): Promise<string> {
  const payload = await postJson<{ message: string }>(
    `/api/cross/quality/submissions/${encodeURIComponent(ticketNo)}/close`,
    { reason },
  )
  return payload.message
}

export async function checkDeliverability(
  ticketNo: string,
): Promise<{ message: string; data: { 可送达: boolean; 须单独关闭: boolean } }> {
  const response = await request(
    `/api/cross/quality/submissions/${encodeURIComponent(ticketNo)}/deliverability`,
  )
  const payload = await response.json()
  if (!response.ok) throw new Error(payload.detail ?? '送达核实失败')
  return { message: payload.message, data: payload.data }
}

export async function checkRecipient(
  ticketNo: string,
): Promise<{ message: string; data: { 具备接收资格: boolean; 登记收件方: string; 发布范围: string } }> {
  const response = await request(
    `/api/cross/quality/submissions/${encodeURIComponent(ticketNo)}/recipient-check`,
  )
  const payload = await response.json()
  if (!response.ok) throw new Error(payload.detail ?? '接收资格核对失败')
  return { message: payload.message, data: payload.data }
}

export async function fetchSubmissionSummary(): Promise<SubmissionSummary> {
  const response = await request('/api/cross/quality/submissions/summary')
  if (!response.ok) throw new Error('送审汇总读取失败')
  return (await response.json()).data
}
