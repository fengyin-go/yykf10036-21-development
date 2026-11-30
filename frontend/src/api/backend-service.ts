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

/* ---------- 释读证据包 ---------- */

export type EvidenceCitation = {
  citation_id: number
  attachment_key: string
  segment: string
  archive_id: number
  archive_no: string | null
  page: string
  sample_no: string
  required: boolean
  compliant: boolean
  excluded_reason: string
  status: string
  stale: boolean
  pending: boolean
  verified: boolean
  note: string | null
  receipt: {
    archive_no: string
    page_snapshot: string
    sample_no_snapshot: string
    accepted_at: string
    package_no: string
  } | null
  conflict: {
    package_page: string
    package_sample_no: string
    current_page: string
    current_sample_no: string
    reason: string
  } | null
  credential: { token: string; status: string } | null
}

export type EvidenceAttachment = {
  attachment_key: string
  segment: string
  citations: EvidenceCitation[]
}

export type EvidenceScope = {
  research_id: number
  research_title: string
  relic: string
  research_status: string
  package_no?: string | null
  attachments: EvidenceAttachment[]
  required_total: number
  received_required: number
  receipt_status: string
  pending: EvidenceCitation[]
  conflicts: EvidenceCitation[]
  archivable: boolean
  todo: string
}

export type EvidenceReceiptResult = {
  ok: boolean
  message: string
  package_no: string
  accepted: EvidenceCitation[]
  duplicated: EvidenceCitation[]
  conflicts: EvidenceCitation[]
  rejected: { attachment_key?: string; archive_id?: number; reason: string }[]
  scope: EvidenceScope
}
export async function downloadEvidencePackage(researchId: number): Promise<void> {
  const response = await request(`/api/evidence/research/${researchId}/package`)
  if (!response.ok) throw new Error('释读证据包下载失败')
  const disposition = response.headers.get('Content-Disposition') ?? ''
  const matched = disposition.match(/filename="([^"]+)"/)
  const url = URL.createObjectURL(await response.blob())
  const anchor = document.createElement('a')
  anchor.href = url
  anchor.download = matched?.[1] ?? `research-${researchId}-evidence-package.zip`
  document.body.appendChild(anchor)
  anchor.click()
  document.body.removeChild(anchor)
  URL.revokeObjectURL(url)
}

export async function loadEvidenceScope(researchId: number): Promise<EvidenceScope> {
  const response = await request(`/api/evidence/research/${researchId}/scope`)
  if (!response.ok) throw new Error('收件范围读取失败')
  return await response.json()
}

export async function receiveEvidencePackage(
  researchId: number,
  blob: Blob,
): Promise<EvidenceReceiptResult> {
  const response = await request(`/api/evidence/research/${researchId}/receive`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/zip' },
    body: blob,
  })
  const payload = await response.json().catch(() => null)
  if (!response.ok) throw new Error(payload?.detail ?? `证据包上传失败（${response.status}）`)
  return payload
}

export async function correctArchive(
  archiveId: number,
  values: { page?: string; sample_no?: string; reason?: string },
): Promise<void> {
  const response = await request(`/api/evidence/archive/${archiveId}/correct`, {
    method: 'POST',
    body: JSON.stringify(values),
  })
  const payload = await response.json().catch(() => null)
  if (!response.ok) throw new Error(payload?.detail ?? '档案更正失败')
}

export async function regenerateCredentials(
  researchId: number,
  attachmentKey: string,
): Promise<{ message: string }> {
  const response = await request(`/api/evidence/research/${researchId}/credentials`, {
    method: 'POST',
    body: JSON.stringify({ attachment_key: attachmentKey }),
  })
  const payload = await response.json().catch(() => null)
  if (!response.ok) throw new Error(payload?.detail ?? '交付凭据生成失败')
  return payload
}

export async function loadOverview(): Promise<OverviewResult> {
  const response = await request('/api/overview')
  if (!response.ok) throw new Error('运营概览读取失败')
  return await response.json()
}
