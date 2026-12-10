<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import {
  api,
  fmt,
  type Catalog,
  type ConstituentPayload,
  type IndicatorDef,
  type MetricKey,
  type Overview,
  type SeriesPayload,
  type SnapshotPayload,
} from '../api'
import ChartPanel from './ChartPanel.vue'
import DateField from './DateField.vue'
import ConstituentTable from './ConstituentTable.vue'
import IndicatorBar from './IndicatorBar.vue'
import MetricTabs from './MetricTabs.vue'
import SnapshotCards from './SnapshotCards.vue'
import VerdictBar from './VerdictBar.vue'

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

// 首屏：一个口径 + 一屏一请求
const metric = ref<MetricKey>((localStorage.getItem('etfinvest:metric') as MetricKey) || 'pe')
const overview = ref<Overview | null>(null)
const loadingOverview = ref(false)
const overviewError = ref('')
const deepOpen = ref(localStorage.getItem('etfinvest:deep') === '1')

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

/** 首屏曲线：单口径 + 五档分位，直接用 overview 的返回，不再单独发 /series */
const overviewChart = computed(() => {
  const o = overview.value
  if (!o || !o.ok || !o.dates?.length) return null
  const z = o.zones || {}
  return {
    dates: o.dates,
    price: o.price?.close || [],
    indicators: [
      {
        expression: o.expression || o.metric,
        values: o.values || [],
        p20: z.p20,
        p40: z.p40,
        p50: z.p50,
        p60: z.p60,
        p80: z.p80,
      },
    ],
  }
})

/** 首屏图只需要当前口径一个名字 */
const overviewLabels = computed<Record<string, string>>(() => {
  const o = overview.value
  if (!o) return {}
  return { [o.expression || o.metric]: o.label }
})

const overviewWindowLabel = computed(() => {
  const w = overview.value?.window
  const map: Record<string, string> = { '1y': '1 年', '3y': '3 年', '5y': '5 年', '10y': '10 年', all: '成立以来' }
  return w ? map[w] || w : '5 年'
})

/** 首屏图标题条副文：口径名 + 固定窗口（overview 请求在 loadOverview 里写死 window:'5y'） */
const overviewCaption = computed(() => {
  const o = overview.value
  if (!o) return ''
  return `${o.label} · 近 ${overviewWindowLabel.value}分位`
})

/** 深入图标题条副文：把当前窗口/区间/指标数印在图上，控件改了什么一眼可见 */
const deepCaption = computed(() => {
  const n = view.value?.indicators.length ?? 0
  const r = RANGE_OPTIONS.find((x) => x.key === rangeKey.value)?.label || rangeKey.value
  return `${windowLabel.value} 分位窗口 · 区间 ${r} · ${n} 条指标`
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
      bands: 5,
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

/** 「最新一天」只有一个口径：当前可见区间的最后一天，其次退回 overview 的最后一天。 */
function latestDate(): string | null {
  const visible = view.value?.dates
  if (visible?.length) return visible[visible.length - 1]
  const all = series.value?.dates
  if (all?.length) return all[all.length - 1]
  return overview.value?.last_date || null
}

function jumpLatest() {
  const d = latestDate()
  if (d) cursorDate.value = d
}

/** 进入页面 / 切指数 / 打开折叠区时，都落在最新一天，而不是留空或停在旧日期 */
function settleCursor(force = false) {
  const latest = latestDate()
  if (!latest) return
  if (force || !cursorDate.value) {
    cursorDate.value = latest
    return
  }
  const first = view.value?.dates?.[0] || series.value?.dates?.[0]
  if (first && (cursorDate.value < first || cursorDate.value > latest)) {
    cursorDate.value = latest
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

async function loadOverview() {
  loadingOverview.value = true
  overviewError.value = ''
  try {
    const res = await api.overview(props.code, { metric: metric.value, window: '5y', range: 'all' })
    overview.value = res
    if (!cursorDate.value && res.ok && res.last_date) cursorDate.value = res.last_date
    if (!res.ok) {
      overviewError.value = res.error || '该口径没有可用数据'
      // 口径缺失时自动退到有数据的那个（不要给用户一个空屏）
      const m = res.meta
      const next: MetricKey | null =
        m?.has_pe ? 'pe' : m?.has_pb ? 'pb' : (m?.has_dividend_yield_est ?? m?.has_dividend_yield) ? 'dividend' : null
      if (next && next !== metric.value) {
        metric.value = next
        return
      }
    }
  } catch (e) {
    overviewError.value = String(e)
    overview.value = null
  } finally {
    loadingOverview.value = false
  }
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
  await Promise.all([loadOverview(), loadSeries(), loadConstituents()])
  settleCursor(true)
  loadSnapshot()
})

watch(
  () => props.code,
  async () => {
    cursorDate.value = null
    overview.value = null
    await Promise.all([loadOverview(), loadSeries(), loadConstituents()])
    settleCursor(true)
    loadSnapshot()
  },
)

watch(metric, async () => {
  localStorage.setItem('etfinvest:metric', metric.value)
  await loadOverview()
})

watch(deepOpen, (v) => {
  localStorage.setItem('etfinvest:deep', v ? '1' : '0')
  // 折叠区一打开就把「观察时点」落到最新一天，否则首屏图没有时点可用
  if (v) settleCursor()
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
  settleCursor()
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

function onDeepToggle(e: Event) {
  deepOpen.value = (e.target as HTMLDetailsElement).open
}

async function openLog() {
  deepOpen.value = true
  if (!showLog.value) await toggleLog()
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
        <button class="ghost" @click="openLog">采集日志</button>
      </div>
    </header>

    <div v-if="error" class="errbox">{{ error }}</div>

    <!-- 第一屏：结论 → 口径 → 三个数字 → 一张图 -->
    <VerdictBar
      :verdicts="overview?.verdicts"
      :stale-days="overview?.stale_days"
      :valuation-last-date="overview?.valuation_last_date"
    />

    <MetricTabs v-model="metric" :meta="overview?.meta || meta" />

    <SnapshotCards :overview="overview" :loading="loadingOverview" />

    <div v-if="overviewError && !overview?.ok" class="errbox">{{ overviewError }}</div>

    <!-- 杠杆 2：首屏亮色结论卡，与下方 .deep 深色工作台拉开容器层级 -->
    <section v-if="overviewChart || loadingOverview" class="chart-primary">
      <ChartPanel
        v-if="overviewChart"
        tone="primary"
        title="当前口径估值"
        :caption="overviewCaption"
        :dates="overviewChart.dates"
        :price="overviewChart.price"
        :indicators="overviewChart.indicators"
        :labels="overviewLabels"
        :cursor-date="cursorDate"
        :window-label="overviewWindowLabel"
        :loading="loadingOverview"
        @cursor="onCursor"
      />
      <div v-else-if="loadingOverview" class="chart-placeholder">计算中…</div>
    </section>

    <!-- 第二屏：深度工具，默认折叠，但一个都没删 -->
    <details class="deep" :open="deepOpen" @toggle="onDeepToggle">
      <summary>
        深入分析<span class="muted tiny">多指标对比 · 任意观察时点 · 自定义表达式 · 区间缩放</span>
      </summary>

      <section class="toolbar">
        <!-- 杠杆 3：控件归属锚定。文案经作用域事实表核准：观察时点是两图共享光标，不能写成“只作用于下方” -->
        <div class="tb-tag">
          <span class="tb-title">下图控制台</span>
          <span class="tb-note">区间 / 分位窗口只作用于下方工作台 · 观察时点为两图共享光标</span>
        </div>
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
          <DateField
            :model-value="cursorDate"
            :min="view?.dates?.[0]"
            :max="view?.dates?.[view.dates.length - 1]"
            @update:model-value="(v) => (cursorDate = v || cursorDate)"
          />
          <button class="ghost tiny" @click="jumpLatest">跳到最新</button>
        </div>
      </section>

      <ChartPanel
        v-if="deepOpen && view"
        title="深入分析工作台"
        :caption="deepCaption"
        :dates="view.dates"
        :price="view.price"
        :indicators="view.indicators"
        :labels="labels"
        :cursor-date="cursorDate"
        :window-label="windowLabel"
        :loading="loadingSeries"
        @cursor="onCursor"
      />

      <div v-if="snapshot?.indicators?.length" class="box snap">
        <div class="label">
          观察时点 {{ snapshot.as_of }}
          <span class="muted tiny">按 {{ windowLabel }} 窗口现算</span>
        </div>
        <div v-for="it in snapshot.indicators" :key="it.expression" class="snap-row tiny">
          <span class="name">{{ labels[it.expression] || it.expression }}</span>
          <span class="num">{{ fmt(it.value, 3) }}</span>
          <span class="num" :class="it.percentile === undefined ? 'muted' : ''">
            {{ it.percentile === undefined ? '—' : `${(it.percentile * 100).toFixed(2)}%` }}
          </span>
          <span class="muted-2">区间 {{ fmt(it.min, 3) }} ~ {{ fmt(it.max, 3) }}</span>
          <span class="muted-2">样本 {{ it.window_days || 0 }} 日</span>
          <span v-if="it.error" class="muted-2">{{ it.error }}</span>
        </div>
      </div>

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
    </details>
  </div>
</template>

<style scoped>
.detail {
  display: flex;
  flex-direction: column;
  gap: 12px;
  max-width: 1220px;
}

.head {
  display: flex;
  align-items: flex-start;
  gap: 16px;
  flex-wrap: wrap;
}

@media (max-width: 900px) {
  .head {
    gap: 12px;
  }

  .head .quote {
    margin-left: 0;
    text-align: left;
  }

  .head .actions {
    margin-left: auto;
  }

  .head .actions button {
    white-space: nowrap;
  }
}

.title h1 {
  margin: 0;
  font-size: var(--fs-title);
  font-weight: 600;
  letter-spacing: 0;
  line-height: 1.25;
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
  font-size: var(--fs-hero);
  line-height: 1.05;
  font-weight: 600;
  letter-spacing: -0.015em;
}

.actions {
  display: flex;
  gap: 6px;
  align-items: center;
}

.errbox {
  background: var(--rich-dim);
  border: 1px solid rgba(242, 119, 92, 0.35);
  color: var(--rich);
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
  border-color: rgba(232, 177, 105, 0.4);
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
.chart-placeholder {
  display: grid;
  place-items: center;
  height: 452px;
  border: 1px dashed var(--line);
  border-radius: 10px;
  color: var(--muted-2);
  font-size: 13px;
}

/* 杠杆 2：首屏亮色结论卡，与 .deep 深色工作台形成层级（灰度下靠明度差可辨） */
.chart-primary {
  background: var(--bg-raised);
  border: 1px solid var(--line);
  border-radius: 10px;
  padding: 10px 12px 2px;
}

/* 杠杆 3：工具栏归属标签，让“这排控件管哪张图”一眼可判 */
.tb-tag {
  display: flex;
  flex-direction: column;
  gap: 2px;
  padding-right: 14px;
  border-right: 1px solid var(--line);
}

.tb-title {
  color: var(--accent);
  font-size: 12.5px;
  font-weight: 600;
}

.tb-note {
  color: var(--muted-2);
  font-size: 11px;
  font-weight: 400;
}

.deep {
  border: 1px solid var(--line);
  border-radius: var(--r-md);
  background: var(--bg-panel);
  padding: 0;
}

.deep > summary {
  cursor: pointer;
  padding: 10px 14px;
  font-size: 13px;
  color: var(--muted);
  display: flex;
  gap: 10px;
  align-items: baseline;
  list-style: none;
}

.deep > summary::-webkit-details-marker {
  display: none;
}

.deep > summary::before {
  content: '▸';
  color: var(--muted-2);
  transition: transform 0.12s;
}

.deep[open] > summary::before {
  transform: rotate(90deg);
}

.deep[open] > summary {
  border-bottom: 1px solid var(--line);
}

.deep > summary:hover {
  color: var(--text);
  background: var(--bg-raised);
}

.deep {
  display: flex;
  flex-direction: column;
  gap: 0;
}

.deep > :deep(*:not(summary)) {
  margin: 12px 14px 0;
}

.deep > :deep(*:last-child) {
  margin-bottom: 14px;
}

.snap .snap-row {
  display: grid;
  grid-template-columns: minmax(120px, 1.4fr) 90px 80px 1.5fr 1fr;
  gap: 10px;
  padding: 4px 0;
  border-bottom: 1px solid var(--line-soft);
  align-items: baseline;
}

.snap .snap-row:last-child {
  border-bottom: none;
}

.snap .name {
  color: var(--muted);
}

.muted-2 {
  color: var(--muted-2);
}
</style>
