<template>
  <section class="page" :data-module="meta.key">
    <header class="page-head">
      <div>
        <h2>{{ meta.name }}</h2>
        <p class="page-desc">{{ meta.desc }}</p>
      </div>
      <div class="page-actions">
        <button class="btn primary" data-testid="open-create" type="button" @click="openCreate">
          登记{{ meta.entity }}
        </button>
        <button class="btn" data-testid="export" type="button" @click="exportRows">
          导出{{ meta.name }}清单
        </button>
      </div>
    </header>

    <div class="stat-row">
      <article v-for="item in stats" :key="item.label" class="stat-card">
        <span class="stat-label">{{ item.label }}</span>
        <strong class="stat-value">{{ item.value }}</strong>
      </article>
    </div>

    <p class="status-legend">
      <span v-for="item in statusSummary" :key="item.status" class="legend-item">
        {{ item.status }}：{{ item.count }}
      </span>
    </p>

    <form class="filter-bar" @submit.prevent="reload">
      <label v-for="field in filterFields" :key="field" class="filter-item">
        <span>{{ field }}</span>
        <input v-model="filters[field]" :data-testid="`filter-${field}`" :placeholder="`按${field}检索`" />
      </label>
      <button class="btn" data-testid="query" type="submit">查询</button>
      <button class="btn ghost" data-testid="reset" type="button" @click="resetFilters">重置条件</button>
    </form>

    <table class="data-table">
      <thead>
        <tr>
          <th v-for="column in meta.fields" :key="column">{{ column }}</th>
          <th>当前状态</th>
          <th>可执行动作</th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="row in rows" :key="String(row.id)" :data-testid="`row-${row.id}`" :data-status="String(row.status)">
          <td v-for="column in meta.fields" :key="column">{{ row[column] ?? '—' }}</td>
          <td>{{ row.status }}</td>
          <td class="row-actions">
            <button
              v-for="action in meta.actions"
              :key="action"
              class="link"
              type="button"
              :data-testid="`action-${row.id}-${action}`"
              @click="runAction(action, row)"
            >
              {{ action }}
            </button>
            <button
              v-if="meta.key === 'research'"
              class="link"
              type="button"
              :data-testid="`evidence-${row.id}`"
              @click="openEvidence(row)"
            >
              释读证据包核对
            </button>
          </td>
        </tr>
        <tr v-if="!rows.length">
          <td :colspan="meta.fields.length + 2" class="empty-state">
            暂无{{ meta.name }}数据，可先登记{{ meta.entity }}
          </td>
        </tr>
      </tbody>
    </table>

    <div v-if="showCreate" class="modal-backdrop" data-testid="create-modal">
      <form class="modal" @submit.prevent="submitCreate">
        <h3>登记{{ meta.entity }}</h3>
        <label v-for="field in meta.fields" :key="field" class="create-field">
          <span>{{ field }}</span>
          <input v-model="createValues[field]" :data-testid="`create-${field}`" required />
        </label>
        <div class="page-actions">
          <button class="btn" type="button" @click="showCreate = false">取消</button>
          <button class="btn primary" data-testid="submit-create" type="submit" :disabled="creating">
            {{ creating ? '提交中…' : '确认登记' }}
          </button>
        </div>
      </form>
    </div>

    <div v-if="showEvidence" class="modal-backdrop" data-testid="evidence-modal">
      <section class="modal evidence-modal">
        <h3>释读证据包收件核对</h3>
        <p class="page-desc">
          研究课题 {{ evidenceResearchId }} · {{ evidenceScope?.research_title }}
          <span v-if="evidenceScope">· {{ evidenceScope.receipt_status }}
            （已核收 {{ evidenceScope.received_required }}/{{ evidenceScope.required_total }} 笔必收引用）</span>
        </p>
        <p v-if="evidenceScope?.todo" class="evidence-todo" data-testid="evidence-todo">
          研究待办：{{ evidenceScope.todo }}
        </p>
        <p v-if="evidenceScope" class="page-desc" data-testid="evidence-archivable">
          收件范围核对：{{ evidenceScope.archivable ? '必收引用已全部核收，可持包办理归档' : '仍有引用待补或冲突，暂不可归档' }}
        </p>

        <div class="page-actions evidence-actions">
          <button class="btn" data-testid="evidence-download" type="button" @click="downloadCurrentPackage">
            下载证据包
          </button>
          <label class="btn evidence-upload">
            上传证据包收件
            <input
              data-testid="evidence-upload"
              type="file"
              accept=".zip,.json,application/zip,application/json"
              @change="uploadEvidence"
            />
          </label>
          <button class="btn ghost" data-testid="evidence-refresh" type="button" @click="refreshEvidence">
            刷新核对
          </button>
        </div>
        <p v-if="evidenceMessage" class="evidence-message" data-testid="evidence-message">{{ evidenceMessage }}</p>

        <table v-if="evidenceScope" class="data-table evidence-table">
          <thead>
            <tr>
              <th>附件</th>
              <th>档案编号</th>
              <th>图页位置</th>
              <th>采样编号</th>
              <th>收件状态</th>
              <th>回执快照</th>
              <th>操作</th>
            </tr>
          </thead>
          <tbody>
            <template v-for="attachment in evidenceScope.attachments" :key="attachment.attachment_key">
              <tr
                v-for="item in attachment.citations"
                :key="item.citation_id"
                :data-testid="`evidence-citation-${item.citation_id}`"
                :data-status="item.status"
              >
                <td>{{ attachment.attachment_key }} · {{ attachment.segment }}</td>
                <td>{{ item.archive_no ?? '—' }}</td>
                <td>{{ item.page || '—' }}</td>
                <td>
                  {{ item.sample_no || '—' }}
                  <span v-if="item.stale" class="evidence-flag">档案已后改编号</span>
                </td>
                <td>
                  {{ item.status }}
                  <span v-if="item.conflict" class="evidence-flag">
                    包内 {{ item.conflict.package_sample_no }} / 当前 {{ item.conflict.current_sample_no }}
                  </span>
                  <span v-else-if="item.excluded_reason" class="evidence-flag">{{ item.excluded_reason }}</span>
                </td>
                <td>
                  <template v-if="item.receipt">
                    {{ item.receipt.page_snapshot }} · {{ item.receipt.sample_no_snapshot }}
                  </template>
                  <template v-else>—</template>
                </td>
                <td class="row-actions">
                  <button
                    v-if="item.archive_id && item.status !== '已核收'"
                    class="link"
                    type="button"
                    :data-testid="`correct-${item.citation_id}`"
                    @click="openCorrection(item)"
                  >
                    更正档案编号
                  </button>
                  <button
                    v-if="!item.compliant && item.status === '无合规来源'"
                    class="link"
                    type="button"
                    :data-testid="`credential-${item.citation_id}`"
                    @click="issueCredential(attachment.attachment_key)"
                  >
                    重新生成交付凭据
                  </button>
                </td>
              </tr>
            </template>
          </tbody>
        </table>

        <form v-if="correcting" class="evidence-correct" @submit.prevent="submitCorrection">
          <h4>更正档案 {{ correcting.archive_no }}</h4>
          <label class="create-field">
            <span>图页位置</span>
            <input v-model="correctionValues.page" :data-testid="'correct-page'" />
          </label>
          <label class="create-field">
            <span>采样编号</span>
            <input v-model="correctionValues.sample_no" :data-testid="'correct-sample'" />
          </label>
          <label class="create-field">
            <span>更正原因</span>
            <input v-model="correctionValues.reason" :data-testid="'correct-reason'" />
          </label>
          <div class="page-actions">
            <button class="btn" type="button" @click="correcting = null">取消</button>
            <button class="btn primary" data-testid="submit-correction" type="submit">提交更正</button>
          </div>
        </form>

        <div class="page-actions evidence-foot">
          <button class="btn" data-testid="close-evidence" type="button" @click="showEvidence = false">关闭</button>
        </div>
      </section>
    </div>

    <footer class="page-foot">
      <span>共 {{ total }} 条{{ meta.name }}记录</span>
      <span v-if="errorMessage" class="error-text">{{ errorMessage }}</span>
    </footer>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'

import {
  correctArchive,
  createEntry,
  downloadEntries,
  downloadEvidencePackage,
  listEntries,
  loadEvidenceScope,
  moduleMeta,
  receiveEvidencePackage,
  regenerateCredentials,
  runAction as applyAction,
} from '@/api/backend-service'
import type { EntryRow } from '@/data/types'
import type { EvidenceCitation, EvidenceScope } from '@/api/backend-service'

const props = defineProps<{ moduleKey: string }>()
const meta = moduleMeta(props.moduleKey)
const rows = ref<EntryRow[]>([])
const total = ref(0)
const errorMessage = ref('')
const filters = ref<Record<string, string>>({})
const filterFields = meta.fields.slice(0, 3)
const showCreate = ref(false)
const creating = ref(false)
const createValues = ref<Record<string, string>>({})
const stats = computed(() => [
  { label: meta.metrics[0], value: total.value },
  { label: meta.metrics[1], value: rows.value.filter((row) => row.status === meta.statuses[1]).length },
  {
    label: meta.metrics[2],
    value: rows.value.filter((row) => row.status === meta.statuses[meta.statuses.length - 1]).length,
  },
])
const statusSummary = computed(() =>
  meta.statuses.map((status) => ({
    status,
    count: rows.value.filter((row) => String(row.status) === status).length,
  })),
)

function resetFilters() {
  filters.value = {}
  void reload()
}

async function exportRows() {
  errorMessage.value = ''
  try {
    await downloadEntries(meta.key, filters.value)
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '导出失败'
  }
}

/* ---------- 释读证据包 ---------- */

const showEvidence = ref(false)
const evidenceResearchId = ref(0)
const evidenceScope = ref<EvidenceScope | null>(null)
const lastResearchId = ref(0)
const evidenceMessage = ref('')
const correcting = ref<EvidenceCitation | null>(null)
const correctionValues = ref<{ page: string; sample_no: string; reason: string }>({
  page: '',
  sample_no: '',
  reason: '',
})

async function openEvidence(row: EntryRow) {
  lastResearchId.value = Number(row.id)
  evidenceResearchId.value = Number(row.id)
  evidenceMessage.value = ''
  correcting.value = null
  showEvidence.value = true
  await refreshEvidence()
}

async function refreshEvidence() {
  try {
    evidenceScope.value = await loadEvidenceScope(evidenceResearchId.value)
  } catch (error) {
    evidenceMessage.value = error instanceof Error ? error.message : '收件范围读取失败'
  }
}

async function exportEvidence() {
  errorMessage.value = ''
  try {
    await downloadEvidencePackage(evidenceResearchId.value)
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '释读证据包下载失败'
  }
}

async function downloadCurrentPackage() {
  evidenceMessage.value = ''
  try {
    await downloadEvidencePackage(evidenceResearchId.value)
  } catch (error) {
    evidenceMessage.value = error instanceof Error ? error.message : '释读证据包下载失败'
  }
}

async function uploadEvidence(event: Event) {
  const input = event.target as HTMLInputElement
  const file = input.files?.[0]
  if (!file) return
  evidenceMessage.value = '正在受理证据包…'
  try {
    const result = await receiveEvidencePackage(evidenceResearchId.value, file)
    evidenceScope.value = result.scope
    evidenceMessage.value = result.message
    await reload()
  } catch (error) {
    evidenceMessage.value = error instanceof Error ? error.message : '证据包上传失败'
  } finally {
    input.value = ''
  }
}

function openCorrection(item: EvidenceCitation) {
  correcting.value = item
  correctionValues.value = {
    page: item.page,
    sample_no: item.conflict?.current_sample_no ?? item.sample_no,
    reason: '',
  }
}

async function submitCorrection() {
  if (!correcting.value?.archive_id) return
  evidenceMessage.value = ''
  try {
    await correctArchive(correcting.value.archive_id, {
      page: correctionValues.value.page,
      sample_no: correctionValues.value.sample_no,
      reason: correctionValues.value.reason,
    })
    correcting.value = null
    evidenceMessage.value = '档案编号已更正；旧回执仍保留受理当时的图页位置与编号'
    await refreshEvidence()
  } catch (error) {
    evidenceMessage.value = error instanceof Error ? error.message : '档案更正失败'
  }
}

async function issueCredential(attachmentKey: string) {
  evidenceMessage.value = ''
  try {
    const result = await regenerateCredentials(evidenceResearchId.value, attachmentKey)
    evidenceMessage.value = result.message
    await refreshEvidence()
  } catch (error) {
    evidenceMessage.value = error instanceof Error ? error.message : '交付凭据生成失败'
  }
}

function openCreate() {
  createValues.value = Object.fromEntries(meta.fields.map((field) => [field, '']))
  errorMessage.value = ''
  showCreate.value = true
}

async function submitCreate() {
  creating.value = true
  errorMessage.value = ''
  try {
    const result = await createEntry(meta.key, createValues.value)
    if (!result.ok) throw new Error(result.message)
    showCreate.value = false
    await reload()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '登记失败'
  } finally {
    creating.value = false
  }
}

async function runAction(action: string, row: EntryRow) {
  errorMessage.value = ''
  try {
    const result = await applyAction(meta.key, Number(row.id), action)
    if (!result.ok) throw new Error(result.message)
    await reload()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '操作失败'
  }
}

async function reload() {
  errorMessage.value = ''
  try {
    const payload = await listEntries(meta.key, filters.value)
    rows.value = payload.items
    total.value = payload.total
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '业务列表读取失败'
  }
}

onMounted(reload)
</script>
