<template>
  <section class="submission-panel" data-testid="quality-submission-panel">
    <header class="panel-head">
      <div>
        <h3>低分站点批量送审</h3>
        <p class="page-desc">
          按分站送审凭据将整改提醒交气象中心审核；断线重试沿用原单号，待送站可单独接续。
        </p>
      </div>
      <div class="line-filter">
        <button
          v-for="item in ['北线', '全部']"
          :key="item"
          class="btn"
          :class="{ primary: line === item }"
          type="button"
          :data-testid="`line-${item}`"
          @click="switchLine(item)"
        >
          {{ item === '全部' ? '全部线路' : item }}
        </button>
      </div>
    </header>

    <div v-if="summary" class="stat-row">
      <article class="stat-card">
        <span class="stat-label">待送审站点</span>
        <strong class="stat-value" data-testid="summary-pending">{{ summary.待送审 }}</strong>
      </article>
      <article class="stat-card">
        <span class="stat-label">等审核站点</span>
        <strong class="stat-value" data-testid="summary-reviewing">{{ summary.等审核 }}</strong>
      </article>
      <article class="stat-card">
        <span class="stat-label">已送达站点</span>
        <strong class="stat-value" data-testid="summary-delivered">{{ summary.已送达 }}</strong>
      </article>
      <article class="stat-card">
        <span class="stat-label">已关闭站点</span>
        <strong class="stat-value" data-testid="summary-closed">{{ summary.已关闭 }}</strong>
      </article>
      <article class="stat-card">
        <span class="stat-label">与预警发布一致</span>
        <strong class="stat-value" data-testid="summary-consistent">
          {{ summary.与预警发布一致 ? '一致' : '不一致' }}
        </strong>
      </article>
    </div>
    <p v-if="summary && summary.不一致项.length" class="error-text">
      {{ summary.不一致项.join('；') }}
    </p>

    <h4>低分站点（评估轮次 {{ summary?.评估轮次 ?? '—' }}）</h4>
    <table class="data-table">
      <thead>
        <tr>
          <th>选择</th><th>站点代码</th><th>站点名称</th><th>线路</th>
          <th>当轮评分</th><th>等级</th><th>送审单号</th><th>送审状态</th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="station in stations" :key="station.station_code">
          <td>
            <input
              type="checkbox"
              :checked="selected.has(station.station_code)"
              :data-testid="`select-${station.station_code}`"
              @change="toggle(station.station_code)"
            />
          </td>
          <td>{{ station.station_code }}</td>
          <td>{{ station.station_name }}</td>
          <td>{{ station.line }}</td>
          <td>{{ station.score }}</td>
          <td>{{ station.level }}</td>
          <td>{{ station.ticket_no ?? '—' }}</td>
          <td>{{ station.submission_status }}</td>
        </tr>
        <tr v-if="!stations.length">
          <td colspan="8" class="empty-state">当前线路没有低于60分的站点</td>
        </tr>
      </tbody>
    </table>
    <div class="panel-actions">
      <button
        class="btn primary"
        type="button"
        data-testid="submit-selected"
        :disabled="busy || !selected.size"
        @click="submitSelected"
      >
        一次提交选中站点
      </button>
      <button class="btn" type="button" data-testid="resume-pending" :disabled="busy" @click="resumePending">
        接续尚待送审站点
      </button>
    </div>

    <h4>送审凭据</h4>
    <table class="data-table">
      <thead>
        <tr>
          <th>单号</th><th>站点</th><th>评分</th><th>类型</th><th>收件方</th>
          <th>状态</th><th>更正自</th><th>操作</th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="ticket in tickets" :key="ticket.单号" :data-testid="`ticket-${ticket.单号}`">
          <td>{{ ticket.单号 }}</td>
          <td>{{ ticket.站点代码 }}</td>
          <td>{{ ticket.评分 }}</td>
          <td>{{ ticket.提醒类型 }}</td>
          <td>{{ ticket.收件方 }}</td>
          <td>{{ ticket.status }}</td>
          <td>{{ ticket.更正自 ?? '—' }}</td>
          <td class="row-actions">
            <button
              class="link"
              type="button"
              :data-testid="`deliver-${ticket.单号}`"
              @click="doDeliverability(ticket.单号)"
            >
              送达核实
            </button>
            <button
              class="link"
              type="button"
              :data-testid="`recipient-${ticket.单号}`"
              @click="doRecipient(ticket.单号)"
            >
              接收资格
            </button>
            <button
              v-if="ticket.status !== '已关闭'"
              class="link"
              type="button"
              :data-testid="`close-${ticket.单号}`"
              @click="doClose(ticket.单号)"
            >
              单独关闭
            </button>
          </td>
        </tr>
        <tr v-if="!tickets.length">
          <td colspan="8" class="empty-state">尚无送审凭据，请先勾选站点一次提交</td>
        </tr>
      </tbody>
    </table>

    <form class="correct-form" @submit.prevent="doCorrect">
      <h4>评分更正</h4>
      <label>
        <span>站点</span>
        <select v-model="correctStation" data-testid="correct-station" required>
          <option value="" disabled>选择站点</option>
          <option v-for="code in correctableStations" :key="code" :value="code">{{ code }}</option>
        </select>
      </label>
      <label>
        <span>更正评分</span>
        <input
          v-model="correctScore"
          type="number"
          min="0"
          max="100"
          step="0.1"
          data-testid="correct-score"
          required
        />
      </label>
      <button class="btn primary" type="submit" data-testid="correct-submit" :disabled="busy">
        提交更正
      </button>
    </form>

    <p v-if="message" class="panel-message" data-testid="panel-message">{{ message }}</p>
    <p v-if="error" class="error-text" data-testid="panel-error">{{ error }}</p>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'

import {
  checkDeliverability,
  checkRecipient,
  closeSubmission,
  correctStationScore,
  fetchLowScoreStations,
  fetchSubmissionSummary,
  fetchSubmissions,
  prepareSubmissions,
  submitSubmissions,
  type LowScoreStation,
  type SubmissionSummary,
  type SubmissionTicket,
} from '@/api/backend-service'

const line = ref('北线')
const stations = ref<LowScoreStation[]>([])
const tickets = ref<SubmissionTicket[]>([])
const summary = ref<SubmissionSummary | null>(null)
const selected = ref<Set<string>>(new Set())
const message = ref('')
const error = ref('')
const busy = ref(false)
const correctStation = ref('')
const correctScore = ref('')

const correctableStations = computed(() => [
  ...new Set(tickets.value.filter((t) => t.status !== '已关闭').map((t) => t.站点代码)),
])

function toggle(code: string) {
  if (selected.value.has(code)) {
    selected.value.delete(code)
  } else {
    selected.value.add(code)
  }
}

async function switchLine(target: string) {
  line.value = target
  await reload()
}

async function run(task: () => Promise<string>) {
  busy.value = true
  error.value = ''
  try {
    message.value = await task()
  } catch (err) {
    message.value = ''
    error.value = err instanceof Error ? err.message : '操作失败'
  } finally {
    busy.value = false
    await reload()
  }
}

async function submitSelected() {
  const codes = [...selected.value]
  await run(async () => {
    const prepared = await prepareSubmissions(codes)
    const submitted = await submitSubmissions(codes)
    return submitted.results
      .map((r) => `${r.站点代码}:${r.处理}(${r.单号})`)
      .join('；') || `已开具${prepared.results.length}张凭据`
  })
  selected.value = new Set()
}

async function resumePending() {
  await run(async () => {
    const pending = stations.value
      .filter((s) => s.submission_status === '待送审')
      .map((s) => s.station_code)
    if (!pending.length) return '没有尚待送审的站点'
    const submitted = await submitSubmissions(pending)
    return submitted.results.map((r) => `${r.站点代码}:${r.处理}`).join('；')
  })
}

async function doCorrect() {
  const score = Number(correctScore.value)
  const station = correctStation.value
  await run(async () => {
    const result = await correctStationScore(station, score)
    return result.message
  })
  correctScore.value = ''
}

async function doDeliverability(ticketNo: string) {
  await run(async () => {
    const result = await checkDeliverability(ticketNo)
    return `${ticketNo}：${result.message}`
  })
}

async function doRecipient(ticketNo: string) {
  await run(async () => {
    const result = await checkRecipient(ticketNo)
    return `${ticketNo}：${result.message}（登记收件方${result.data.登记收件方}）`
  })
}

async function doClose(ticketNo: string) {
  await run(async () => `${ticketNo}：${await closeSubmission(ticketNo, '值班员单独关闭')}`)
}

async function reload() {
  try {
    const [stationList, ticketList, summaryData] = await Promise.all([
      fetchLowScoreStations(line.value === '全部' ? '' : line.value),
      fetchSubmissions(),
      fetchSubmissionSummary(),
    ])
    stations.value = stationList
    tickets.value = ticketList
    summary.value = summaryData
  } catch (err) {
    error.value = err instanceof Error ? err.message : '送审数据读取失败'
  }
}

onMounted(reload)
</script>

<style scoped>
.submission-panel {
  margin: 16px 0;
  padding: 16px;
  background: #fff;
  border: 1px solid var(--border);
  border-radius: 8px;
}
.panel-head {
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  gap: 12px;
}
.panel-head h3,
.submission-panel h4 {
  margin: 4px 0 8px;
}
.line-filter {
  display: flex;
  gap: 8px;
}
.panel-actions {
  display: flex;
  gap: 10px;
  margin: 10px 0 16px;
}
.correct-form {
  display: flex;
  align-items: flex-end;
  gap: 12px;
  flex-wrap: wrap;
  margin-top: 16px;
}
.correct-form h4 {
  width: 100%;
}
.correct-form label span {
  display: block;
  font-size: 12px;
  color: var(--muted);
  margin-bottom: 4px;
}
.correct-form input,
.correct-form select {
  padding: 6px 10px;
  border: 1px solid var(--border);
  border-radius: 6px;
  font-size: 13px;
}
.panel-message {
  color: #15803d;
  font-size: 13px;
}
</style>
