<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import {
  api,
  fmt,
  type Catalog,
  type ConstituentPayload,
  type IndicatorDef,
  type SeriesPayload,
  type SnapshotPayload,
} from '../api'
import ChartPanel from './ChartPanel.vue'
import ConstituentTable from './ConstituentTable.vue'
import IndicatorBar from './IndicatorBar.vue'
import SnapshotCards from './SnapshotCards.vue'

const props = defineProps<{ code: string; catalog: Catalog | null }>()
const emit = defineEmits<{ (e: 'synced'): void }>()

const DEFAULT_EXPRS = ['pe', '(pe + pb) / 2']

const expressions = ref<string[]>(loadExprs())
const windowKey = ref<string>(localStorage.getItem('etfinvest:window') || '10y')
const rangeKey = ref<string>(localStorage.getItem('etfinvest:range') || 'all')
const cursorDate = ref<string | null>(null)
const series = ref<SeriesPayload | null>(null)
const snapshot = ref<SnapshotPayload | null>(null)
const constituents = ref<ConstituentPayload | null>(null)
const labels = ref<Record<string, string>>({})
const custom = ref<IndicatorDef[]>([])

const loadingSeries = ref(false)
const loadingSnap = ref(false)
const syncing = ref(false)
const error = ref('')
const showLog = ref(false)
const runs = ref<{ id: string; status: string; target: string; message: string; started_at: string }[]>([])

let snapTimer: number | undefined

function loadExprs(): string[] {
  try {
    const raw = localStorage.getItem('etfinvest:exprs')
    const parsed = raw ? JSON.parse(raw) : null
    return Array.isArray(parsed) && parsed.length ? parsed : [...DEFAULT_EXPRS]
  } catch {
    return [...DEFAULT_EXPRS]
  }
}

const WINDOW_OPTIONS = [
  { key: '3y', label: '3 年' },
  { key: '5y', label: '5 年' },
  { key: '10y', label: '10 年' },
  { key: 'all', label: '成立以来' },
]

const RANGE_OPTIONS = [
  { key: '1y', label: '1Y', days: 365 },
  { key: '3y', label: '3Y', days: 365 * 3 },
  { key: '5y', label: '5Y', days: 365 * 5 },
  { key: '10y', label: '10Y', days: 365 * 10 },
  { key: 'all', label: '全部', days: 0 },
]

const windowLabel = computed(() => WINDOW_OPTIONS.find((w) => w.key === windowKey.value)?.label || windowKey.value)

const meta = computed(() => series.value?.meta)

/** 客户端切片：图表区间只影响「看多长」，不影响指标计算（分位始终按窗口算） */
const view = computed(() => {
  const s = series.value
  if (!s) return null
  const opt = RANGE_OPTIONS.find((r) => r.key === rangeKey.value)
  let startIdx = 0
  if (opt && opt.days > 0 && s.dates.length) {
    const last = new Date(s.dates[s.dates.length - 1]).getTime()
    const cutoff = last - opt.days * 86400000
    const cutoffStr = new Date(cutoff).toISOString().slice(0, 10)
    const found = s.dates.findIndex((d) => d >= cutoffStr)
    startIdx = found < 0 ? 0 : found
  }
  const dates = s.dates.slice(startIdx)
  const price = s.price.close.slice(startIdx)
  const indicators = s.indicators.map((ind) => ({
    ...ind,
    values: ind.values.slice(startIdx),
    p30: ind.p30?.slice(startIdx),
    p50: ind.p50?.slice(startIdx),
    p70: ind.p70?.slice(startIdx),
  }))
  return { dates, price, indicators }
})

async function loadCustomIndicators() {
  try {
    const res = await api.indicators()
    custom.value = res.custom || []
    const map: Record<string, string> = {}
    for (const b of res.builtin) map[b.expression] = b.name
    for (const c of res.custom) map[c.expression] = c.name
    labels.value = { ...map, ...labels.value }
  } catch {
    /* 自定义指标读不到不影响主流程 */
  }
}

async function loadSeries(keepCursor = true) {
  loadingSeries.value = true
  error.value = ''
  const prevDate = cursorDate.value
  try {
    const payload = await api.series(props.code, {
      expressions: expressions.value.join(','),
      window: windowKey.value,
    })
    series.value = payload
    const map = { ...labels.value }
    for (const b of props.catalog?.builtin_indicators || []) map[b.expression] = b.name
    labels.value = map
    if (!keepCursor || !prevDate) {
      cursorDate.value = payload.dates[payload.dates.length - 1] || null
    } else if (!payload.dates.includes(prevDate)) {
      cursorDate.value = payload.dates[payload.dates.length - 1] || null
    }
    // 若当前表达式的说明还没名字，用输入时的名字兜底
    for (const ind of payload.indicators) {
      if (!labels.value[ind.expression]) labels.value[ind.expression] = ind.expression
    }
  } catch (e) {
    error.value = String(e)
    series.value = null
  } finally {
    loadingSeries.value = false
  }
}

async function loadSnapshot() {
  if (!cursorDate.value) return
  loadingSnap.value = true
  try {
    snapshot.value = await api.snapshot(props.code, {
      expressions: expressions.value.join(','),
      as_of: cursorDate.value,
      window: windowKey.value,
    })
  } catch (e) {
    error.value = String(e)
  } finally {
    loadingSnap.value = false
  }
}

function scheduleSnapshot() {
  window.clearTimeout(snapTimer)
  snapTimer = window.setTimeout(loadSnapshot, 120)
}

async function loadConstituents() {
  try {
    constituents.value = await api.constituents(props.code, 10)
  } catch {
    constituents.value = null
  }
}

onMounted(async () => {
  await loadCustomIndicators()
  await Promise.all([loadSeries(), loadConstituents()])
  loadSnapshot()
})

function onCursor(date: string) {
  cursorDate.value = date
}

watch(cursorDate, scheduleSnapshot)

watch([expressions, windowKey], async () => {
  localStorage.setItem('etfinvest:exprs', JSON.stringify(expressions.value))
  localStorage.setItem('etfinvest:window', windowKey.value)
  await loadSeries()
  await loadSnapshot()
})

watch(rangeKey, (v) => {
  localStorage.setItem('etfinvest:range', v)
  const dates = view.value?.dates
  if (dates?.length && cursorDate.value && cursorDate.value < dates[0]) {
    cursorDate.value = dates[dates.length - 1]
  }
})

function onIndicatorAdded(payload: { expression: string; label: string }) {
  labels.value = { ...labels.value, [payload.expression]: payload.label }
  const next = [...expressions.value]
  if (!next.includes(payload.expression)) {
    if (next.length >= 3) next.pop()
    next.push(payload.expression)
  }
  expressions.value = next
}

async function syncNow() {
  syncing.value = true
  error.value = ''
  try {
    const res = await api.syncIndex(props.code)
    if (res.status === 'error') error.value = res.messages.join('; ')
    await loadSeries()
    await loadConstituents()
    loadSnapshot()
    emit('synced')
  } catch (e) {
    error.value = String(e)
  } finally {
    syncing.value = false
  }
}

async function toggleLog() {
  showLog.value = !showLog.value
  if (showLog.value) {
    const res = await api.runs(30)
    runs.value = res.items.filter((r) => r.target === props.code).slice(0, 8)
  }
}

const availability = computed<Record<string, boolean>>(() => {
  const m = meta.value
  if (!m) return {}
  return {
    pe: m.has_pe,
    pb: m.has_pb,
    roe: m.has_roe,
    dividend_yield: m.has_dividend_yield,
    dividend_yield_est: m.has_dividend_yield_est !== false,
    bond_yield: !!m.bond_yield_from,
  }
})

const coverage = computed(() => {
  const m = meta.value
  if (!m) return []
  const out: string[] = []
  out.push(`日线 ${m.first_date} ~ ${m.last_date}（${m.rows} 行）`)
  const peText: Record<string, string> = {
    none: 'PE：无可用源',
    csindex_daily: 'PE：中证官方日频',
    danjuan_weekly_reanchored: 'PE：蛋卷周频按点位重锚（该指数无官方日频 PE）',
    'csindex_daily+danjuan_weekly_reanchored': 'PE：中证官方日频（稀疏日由蛋卷周频重锚补）',
  }
  out.push(peText[m.pe_source] || `PE：${m.pe_source}`)
  out.push(m.has_pb ? 'PB：蛋卷周频按点位重锚为日频' : 'PB：无可用源（蛋卷未覆盖该指数）')
  if (!m.bond_yield_from) out.push('缺 10Y 国债 → 股债利差不可用（终端跑 python -m etfinvest macro）')
  else out.push(`国债收益率自 ${m.bond_yield_from} 起`)
  return out
})
</script>

<template>
  <div class="detail">
    <header class="head">
      <div class="title">
        <h1>{{ meta?.name || code }}</h1>
        <div class="sub tiny muted">
          <span class="num">{{ code }}</span>
          <span v-if="meta?.category" class="tag">{{ meta.category }}</span>
          <span v-if="meta" class="num">{{ meta.first_date }} → {{ meta.last_date }}</span>
        </div>
      </div>
      <div class="quote">
        <div class="price num">{{ fmt(view?.price?.[view.price.length - 1]) }}</div>
        <div class="tiny muted">{{ meta?.last_date }} 收盘</div>
      </div>
      <div class="actions">
        <button :disabled="syncing" @click="syncNow">{{ syncing ? '同步中…' : '同步本指数' }}</button>
        <button class="ghost" @click="toggleLog">采集日志</button>
      </div>
    </header>

    <div v-if="error" class="errbox">{{ error }}</div>

    <section class="toolbar">
      <div class="group">
        <span class="label">图表区间</span>
        <button
          v-for="r in RANGE_OPTIONS"
          :key="r.key"
          class="seg"
          :class="{ on: rangeKey === r.key }"
          @click="rangeKey = r.key"
        >
          {{ r.label }}
        </button>
      </div>
      <div class="group">
        <span class="label">分位窗口</span>
        <button
          v-for="w in WINDOW_OPTIONS"
          :key="w.key"
          class="seg"
          :class="{ on: windowKey === w.key }"
          @click="windowKey = w.key"
        >
          {{ w.label }}
        </button>
      </div>
      <div class="group grow">
        <span class="label">观察时点</span>
        <input
          type="date"
          class="num"
          :value="cursorDate || ''"
          :min="view?.dates?.[0]"
          :max="view?.dates?.[view.dates.length - 1]"
          @change="(e) => (cursorDate = (e.target as HTMLInputElement).value || cursorDate)"
        />
        <button class="ghost tiny" @click="cursorDate = view?.dates?.[view.dates.length - 1] || cursorDate">
          跳到最新
        </button>
      </div>
    </section>

    <ChartPanel
      v-if="view"
      :dates="view.dates"
      :price="view.price"
      :indicators="view.indicators"
      :labels="labels"
      :cursor-date="cursorDate"
      :window-label="windowLabel"
      :loading="loadingSeries"
      @cursor="onCursor"
    />

    <SnapshotCards :snapshot="snapshot" :labels="labels" :window-label="windowLabel" :loading="loadingSnap" />

    <IndicatorBar
      :catalog="catalog"
      :custom="custom"
      :selected="expressions"
      :labels="labels"
      :code="code"
      :window="windowKey"
      :availability="availability"
      @update:selected="(v) => (expressions = v)"
      @added="onIndicatorAdded"
      @changed="loadCustomIndicators"
    />

    <div class="grid2">
      <ConstituentTable :payload="constituents" :code="code" />
      <div class="box">
        <div class="label">数据来源与口径</div>
        <ul class="cov">
          <li v-for="line in coverage" :key="line" class="tiny">{{ line }}</li>
        </ul>
        <div class="tiny muted note">
          PB 日频化：PB_日 = PB_周锚 × 收盘_日 / 收盘_周锚（净资产按季度变动，周内估值变化全来自价格）。
          分位不预计算，每次按观察时点用窗口函数现算。
        </div>
      </div>
    </div>

    <div v-if="showLog" class="box log">
      <div class="label">最近采集</div>
      <div v-if="!runs.length" class="tiny muted">没有记录</div>
      <div v-for="r in runs" :key="r.id" class="log-row tiny">
        <span class="num muted">{{ r.started_at.slice(0, 19) }}</span>
        <span class="status" :class="r.status">{{ r.status }}</span>
        <span class="msg">{{ r.message }}</span>
      </div>
    </div>
  </div>
</template>

<style scoped>
.detail {
  display: flex;
  flex-direction: column;
  gap: 16px;
  max-width: 1220px;
}

.head {
  display: flex;
  align-items: flex-start;
  gap: 20px;
}

.title h1 {
  margin: 0;
  font-size: 22px;
  font-weight: 600;
  letter-spacing: 0.01em;
}

.sub {
  display: flex;
  gap: 9px;
  align-items: center;
  margin-top: 4px;
}

.tag {
  border: 1px solid var(--line);
  border-radius: 999px;
  padding: 0 7px;
  color: var(--muted);
}

.quote {
  margin-left: auto;
  text-align: right;
}

.price {
  font-size: 24px;
  line-height: 1.1;
}

.actions {
  display: flex;
  gap: 6px;
  align-items: center;
}

.errbox {
  background: rgba(224, 87, 79, 0.12);
  border: 1px solid rgba(224, 87, 79, 0.35);
  color: #ffb3ad;
  padding: 9px 12px;
  border-radius: 8px;
  font-size: 13px;
}

.toolbar {
  display: flex;
  gap: 18px;
  flex-wrap: wrap;
  align-items: center;
  padding: 8px 10px;
  background: var(--bg-panel);
  border: 1px solid var(--line);
  border-radius: 10px;
}

.group {
  display: flex;
  align-items: center;
  gap: 4px;
}

.group.grow {
  margin-left: auto;
}

.group .label {
  margin-right: 4px;
}

.seg {
  padding: 3px 8px;
  font-size: 12.5px;
  border-radius: 6px;
  background: transparent;
  border: 1px solid transparent;
  color: var(--muted);
}

.seg:hover {
  color: var(--text);
  background: var(--bg-raised);
}

.seg.on {
  color: var(--accent);
  border-color: rgba(224, 164, 88, 0.4);
  background: var(--accent-dim);
}

.grid2 {
  display: grid;
  grid-template-columns: minmax(0, 1.35fr) minmax(0, 1fr);
  gap: 12px;
}

@media (max-width: 1080px) {
  .grid2 {
    grid-template-columns: 1fr;
  }
}

.box {
  background: var(--bg-panel);
  border: 1px solid var(--line);
  border-radius: 10px;
  padding: 12px 14px;
}

.cov {
  margin: 8px 0 0;
  padding-left: 16px;
  color: var(--muted);
  line-height: 1.85;
}

.note {
  margin-top: 10px;
  line-height: 1.7;
  border-top: 1px solid var(--line-soft);
  padding-top: 9px;
}

.log {
  margin-top: 2px;
}

.log-row {
  display: flex;
  gap: 10px;
  padding: 3px 0;
  border-bottom: 1px solid var(--line-soft);
  color: var(--muted);
}

.status {
  font-family: var(--mono);
  font-size: 11px;
  text-transform: uppercase;
}

.status.ok {
  color: var(--cheap);
}
.status.partial {
  color: var(--accent);
}
.status.error {
  color: var(--rich);
}

.msg {
  flex: 1;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
</style>
