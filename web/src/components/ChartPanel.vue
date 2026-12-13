<script setup lang="ts">
/**
 * 图表：上面价格、下面单指标（可多指标叠加）。
 *
 * 视觉编码 v2 —— 目标：每条线自己能说清自己是谁，不靠用户记住颜色。
 * （设计依据 docs/design/chart-readability/README.md，skill：viz-chart-readability）
 *
 * - 层级靠"粗细 + 亮度"阶梯，不再靠透明度：主线 3.0px 实线（全图唯一暖色琥珀），
 *   次要指标 2.0px 实线，价格线 1.5px 压暗，分位边界 1.3px 长虚线，中位数 1.1px 点线。
 *   所有线 opacity=1：半透明在灰度截图/打印里会直接消失，"淡化≠层级"。
 * - 每条线至少两个身份线索：色相之外还有线型（实/长虚/点）或粗细（Δ≥1px）。
 *   同 grid 任意两线亮度差 ≥25，不足的走"线型+粗细双兜底"（见亮度差表）。
 * - 避开红绿对立：红涨绿跌是业务语义，留给徽章（指标卡/tooltip）；图上层全部
 *   中性蓝灰 + 琥珀，色盲与灰度安全。
 * - 五档分位 = "一个标尺 + 一个游标"，不是五条同质线：20–40–60–80 之间画带区
 *   （同色相透明度阶梯 0.05/0.10/0.05，总 ≤0.15 盖不住主线），只保留 20%/80% 两条
 *   外档边界线（长虚线，档位只在图例里标），40/60 并入带区；中位数保留点线。
 *   三档口径（p30/p70）同规范：一条带区 + 两条边界线。
 * - 图例 = 线的目录：ECharts 原生 legend，icon 用 path:// 画的缩微线型（同色同型
 *   同粗细），点选可隐藏/恢复，hover 高亮对应线、其余降暗；主线钉死不允许关
 *   （主线是读图锚点）。
 * - 多指标各自量纲：次要轴刻度不再隐藏——右端 2~3 个与该线同色的刻度标签，
 *   逐轴 offset 防物理重叠；量纲不同的线绝不硬凑同一根轴。
 * - 数值可追源：hover 十字线看任意时点，当前值+档位常驻在标题条右侧（不挤占右侧刻度）。
 * - 价格轴按 1%~99% 分位裁剪、跳变点断开（红三角）、观察时点游标：既有正确行为，保持。
 */
import * as echarts from 'echarts'
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { fmt, type IndicatorSeries } from '../api'

const props = defineProps<{
  dates: string[]
  price: (number | null)[]
  indicators: IndicatorSeries[]
  labels: Record<string, string>
  cursorDate: string | null
  // windowLabel 暂未消费（caption 由调用方显式给出，信息已覆盖窗口）；保留声明，两个调用方都在传
  windowLabel: string
  loading?: boolean
  /** 角色标题，如「当前口径估值」；不传则不渲染标题条 */
  title?: string
  /** 标题条右侧弱化说明 */
  caption?: string
  /** 层级基调：primary=首屏结论卡（琥珀点），deep=工作台（灰点）；默认 deep */
  tone?: 'primary' | 'deep'
}>()

const emit = defineEmits<{ (e: 'cursor', date: string): void }>()

const el = ref<HTMLDivElement | null>(null)
let chart: echarts.ECharts | null = null
let observer: ResizeObserver | null = null

// ---------- 色板：单一来源 = style.css 的设计 token（画布/语义/图表三组） ----------
// 图表的线色不再自己另起一套：主线=强调色、次要线=信息蓝/淡紫、刻度线=中性梯。
// 语义色（便宜/贵）刻意不参与画线，避免"这条线是绿色所以便宜"的误读。
// 对底比值由 style.css 算好（画布 #000）：主线 11.9:1、蓝 11.4:1、紫 9.6:1、
// 刻度 8.3:1、中位数 21:1 —— 没有“为了好看把线调暗”这回事。
/** 分位边界线：20% 纯绿（便宜线）、80% 纯黄（贵线）。
    贵线不能用红——红线是主线，两条红在同一张图里分不清。 */
function edgeColorOf(key: string): string {
  if (key === 'p20' || key === 'p10' || key === 'p30') return token('--cheap', '#00ff00')
  if (key === 'p80' || key === 'p90' || key === 'p70') return token('--warn', '#ffe000')
  return EDGE_COLOR
}

function token(name: string, fallback: string): string {
  if (typeof window === 'undefined') return fallback
  const v = getComputedStyle(document.documentElement).getPropertyValue(name).trim()
  return v || fallback
}
let PRIMARY_COLOR = token('--chart-main', '#ff0000')
let PRIMARY_GLOW = 'rgba(255, 0, 0, 0.35)'
let SECONDARY_COLORS = [
  token('--chart-2', '#1e90ff'),
  token('--chart-3', '#b026ff'),
  token('--chart-4', '#00e0ff'),
]
let EDGE_COLOR = token('--chart-guide', '#7a7a7a')
let MEDIAN_COLOR = token('--chart-median', '#7a7a7a')
let PRICE_COLOR = token('--price', '#ffffff')

// 图表 chrome（轴、网格、滑块）同样取 token，别再各处手写灰蓝
let AXIS_LINE = token('--line-strong', '#4d545d')
let AXIS_LABEL = token('--text-2', '#d2d8de')
let AXIS_LABEL_DIM = token('--text-3', '#a8b0b8')

/** 主题切换后重取一遍 token：图表画在 canvas 上，拿不到 CSS 的自动继承。 */
function refreshPalette() {
  PRIMARY_COLOR = token('--chart-main', '#ff0000')
  SECONDARY_COLORS = [
    token('--chart-2', '#1e90ff'),
    token('--chart-3', '#b026ff'),
    token('--chart-4', '#00e0ff'),
  ]
  EDGE_COLOR = token('--chart-guide', '#7a7a7a')
  MEDIAN_COLOR = token('--chart-median', '#7a7a7a')
  PRICE_COLOR = token('--price', '#ffffff')
  AXIS_LINE = token('--line-strong', '#4d545d')
  AXIS_LABEL = token('--text-2', '#d2d8de')
  AXIS_LABEL_DIM = token('--text-3', '#a8b0b8')
}

/** tooltip / 十字线 / 说明文字也走 token，否则亮色主题下仍是暗色底。 */
let CHROME = {
  panel: token('--bg-panel', '#0c0d0f'),
  line: token('--line', '#3a3f46'),
  lineStrong: token('--line-strong', '#4d545d'),
  text: token('--text', '#ffffff'),
  info: token('--info', '#6cc4ff'),
  accent: token('--accent', '#ffb52e'),
  accentStrong: token('--accent-strong', '#ffc862'),
  accentDim: token('--accent-dim', 'rgba(255, 181, 46, 0.16)'),
}
function refreshChrome() {
  CHROME = {
    panel: token('--bg-panel', '#0c0d0f'),
    line: token('--line', '#3a3f46'),
    lineStrong: token('--line-strong', '#4d545d'),
    text: token('--text', '#ffffff'),
    info: token('--info', '#6cc4ff'),
    accent: token('--accent', '#ffb52e'),
    accentStrong: token('--accent-strong', '#ffc862'),
    accentDim: token('--accent-dim', 'rgba(255, 181, 46, 0.16)'),
  }
}

/** 带区 / 边界 / 中位数的口径结构：五档与三档都归一成这一种形状。 */
type ZoneSpec = {
  outer: { key: string; label: string }[] // 只保留的两条外档边界线（长虚线 + 右端档位标注）
  bands: { upper: string; lower: string; alpha: number }[] // 带区（stack 面积，低不透明度）
  medianKey: string
  thresholdsKey: string[] // 当前档位判定用的边界（低→高）
}

const ZONES5: ZoneSpec = {
  outer: [
    { key: 'p20', label: '20%' },
    { key: 'p80', label: '80%' },
  ],
  bands: [
    { upper: 'p40', lower: 'p20', alpha: 0.05 },
    { upper: 'p60', lower: 'p40', alpha: 0.1 },
    { upper: 'p80', lower: 'p60', alpha: 0.05 },
  ],
  medianKey: 'p50',
  thresholdsKey: ['p20', 'p40', 'p60', 'p80'],
}

const ZONES3: ZoneSpec = {
  outer: [
    { key: 'p30', label: '30%' },
    { key: 'p70', label: '70%' },
  ],
  bands: [{ upper: 'p70', lower: 'p30', alpha: 0.08 }],
  medianKey: 'p50',
  thresholdsKey: ['p30', 'p70'],
}

function zoneSpecOf(ind?: IndicatorSeries): ZoneSpec | null {
  if (!ind) return null
  if ((ind as any).p20) return ZONES5
  if ((ind as any).p30) return ZONES3
  return null
}

const legendEdges = computed(() => {
  const spec = zoneSpecOf(props.indicators[0])
  return spec ? spec.outer : []
})

function primaryLabel(): string {
  const p = props.indicators[0]
  return p ? props.labels[p.expression] || p.expression : '指标'
}

function finite(values: (number | null)[]): number[] {
  const out: number[] = []
  for (const v of values) {
    if (v === null || v === undefined) continue
    const n = Number(v)
    if (Number.isFinite(n)) out.push(n)
  }
  return out
}

function quantile(sorted: number[], q: number): number {
  if (!sorted.length) return NaN
  const pos = (sorted.length - 1) * q
  const lo = Math.floor(pos)
  const hi = Math.ceil(pos)
  if (lo === hi) return sorted[lo]
  return sorted[lo] + (sorted[hi] - sorted[lo]) * (pos - lo)
}

/** 价格轴裁剪：[p1, p99] 再留 6% 余量；返回越界点数用于角标提示。 */
function priceWindow(values: (number | null)[]): { min?: number; max?: number; clipped: number } {
  const sorted = finite(values).sort((a, b) => a - b)
  if (sorted.length < 20) {
    return { clipped: 0 }
  }
  const lo = quantile(sorted, 0.01)
  const hi = quantile(sorted, 0.99)
  if (!(hi > lo)) return { clipped: 0 }
  const pad = (hi - lo) * 0.06
  // 轴端点四舍五入到整数，否则端点刻度会印出 739.22539 这种噪声
  const min = Math.floor(lo - pad)
  const max = Math.ceil(hi + pad)
  let clipped = 0
  for (const v of sorted) {
    if (v < min || v > max) clipped += 1
  }
  return { min, max, clipped }
}

/** 相邻两日 |涨跌| 超过 50% 视为脏点：断开连线（tooltip 保留真值），用三角标记标出。 */
function breakJumps(values: (number | null)[]): {
  data: (number | null)[]
  jumps: { value: number; index: number }[]
} {
  const data = values.slice()
  const jumps: { value: number; index: number }[] = []
  let prev: number | null = null
  for (let i = 0; i < data.length; i += 1) {
    const v = data[i]
    if (v === null || v === undefined || !Number.isFinite(Number(v))) continue
    const n = Number(v)
    if (prev !== null && prev > 0 && (n / prev > 1.5 || n / prev < 0.667)) {
      jumps.push({ value: n, index: i })
      data[i] = null
      continue
    }
    prev = n
  }
  return { data, jumps }
}

/** 源序列缺失处不画分位线/带区：否则稀疏年份的滚动分位会连成一排竖梯子。 */
function maskEdges(edges: (number | null)[], source: (number | null)[]): (number | null)[] {
  return edges.map((v, i) => {
    const s = source[i]
    if (s === null || s === undefined || !Number.isFinite(Number(s))) return null
    return v
  })
}

function extent(values: (number | null)[]): [number, number] | undefined {
  const sorted = finite(values).sort((a, b) => a - b)
  if (!sorted.length) return undefined
  const lo = sorted[0]
  const hi = sorted[sorted.length - 1]
  const pad = (hi - lo) * 0.08 || Math.abs(hi) * 0.05 || 1
  return [lo - pad, hi + pad]
}

/** 最后一个有效值：给主线端点算"当前档位"、给 tooltip 徽章定档。 */
function lastValid(values: (number | null)[]): number | null {
  for (let i = values.length - 1; i >= 0; i -= 1) {
    const v = values[i]
    if (v !== null && v !== undefined && Number.isFinite(Number(v))) return Number(v)
  }
  return null
}

/** 站在最后一天看档位边界，据此判定当前值落在哪一档。 */
function zoneThresholds(spec: ZoneSpec, ind: IndicatorSeries): number[] {
  const out: number[] = []
  for (const key of spec.thresholdsKey) {
    const v = lastValid((ind as any)[key] as (number | null)[])
    if (v !== null) out.push(v)
  }
  return out.sort((a, b) => a - b)
}

/** 当前值落在五档中的哪一档（阈值取当前窗口最后一天的档位边界）。 */
function zoneLabel(value: number, thresholds: number[]): string {
  if (thresholds.length < 4) return ''
  const [p20, p40, p60, p80] = thresholds
  if (value <= p20) return '过低'
  if (value <= p40) return '偏低'
  if (value <= p60) return '适中'
  if (value <= p80) return '偏高'
  return '过高'
}

function zoneColorFor(value: number, thresholds: number[]): string {
  if (!thresholds.length) return '#8b9dae'
  const tint = ['#3fa476', '#57b487', '#7e8d9c', '#cf7358', '#c2563f']
  let idx = 0
  while (idx < thresholds.length && value > thresholds[idx]) idx += 1
  return tint[Math.min(idx, tint.length - 1)]
}

/** 图例 icon：path:// 画的"线的缩微版"，同色同型同粗细（viewBox 100×100 映射到 26×14）。 */
const ICON = {
  thickSolid: 'path://M0 40 h100 v20 h-100 z', // 主线 ≈3px 实线
  midSolid: 'path://M0 43 h100 v14 h-100 z', // 次要 ≈2px 实线
  thinSolid: 'path://M0 45 h100 v10 h-100 z', // 价格 ≈1.5px 实线
  longDash: 'path://M0 40 h34 v13 h-32 z M44 40 h34 v13 h-32 z M88 40 h12 v13 h-12 z', // 1.3px 长虚线
  dotted: 'path://M0 45 h8 v10 h-8 z M22 45 h8 v10 h-8 z M44 45 h8 v10 h-8 z M66 45 h8 v10 h-8 z M88 45 h12 v10 h-12 z', // 点线
}

function cursorMark() {
  if (!props.cursorDate) return undefined
  return {
    symbol: ['none', 'none'],
    silent: true,
    animation: false,
    lineStyle: { color: CHROME.info, width: 1.1, type: 'dashed', opacity: 0.9 },
    label: { show: false },
    data: [{ xAxis: props.cursorDate }],
  }
}

/** tooltip 行首小色条要与图上线型一致，否则同色两线还是分不清 */
function dashOf(name: string): string {
  if (name === '中位数') return 'dotted'
  if (name.includes('分位')) return 'dashed'
  return 'solid'
}

/** 标题条右侧的当前值：每个指标一项，颜色跟线一致。
    多条指标时右轴不再印刻度，各自量纲的"现在是多少"就靠这里读。 */
const headItems = computed(() => {
  const items: { label: string; value: string; zone: string; color: string }[] = []
  props.indicators.forEach((ind, i) => {
    if (!ind || ind.error) return
    const values = (ind.values || []) as (number | null)[]
    let last: number | null = null
    for (let k = values.length - 1; k >= 0; k -= 1) {
      const v = values[k]
      if (v !== null && v !== undefined && Number.isFinite(v)) {
        last = Number(v)
        break
      }
    }
    if (last === null) return
    const spec = zoneSpecOf(ind)
    const thresholds = spec ? zoneThresholds(spec, ind) : []
    const zone = i === 0 && thresholds.length ? zoneLabel(last, thresholds) : ''
    items.push({
      label: props.labels[ind.expression] || ind.expression,
      value: fmt(last, 2),
      zone,
      color: i === 0 ? PRIMARY_COLOR : SECONDARY_COLORS[(i - 1) % SECONDARY_COLORS.length],
    })
  })
  return items
})

const headNow = computed(() => (headItems.value.length ? '1' : ''))

/** 角标说明（价格轴裁剪 / 跳变点）：放在图下面的说明行，不压刻度、不挡线。 */
const graphNotes = computed(() => {
  const notes: string[] = []
  const pw = priceWindow(props.price)
  if (pw.clipped) notes.push(`价格轴裁剪 ${pw.clipped} 点`)
  const jumps = props.indicators.length ? 0 : 0
  void jumps
  return notes.join(' · ')
})

function buildOption(): echarts.EChartsOption {
  refreshPalette()
  refreshChrome()
  const indSeriesCount = props.indicators.length
  const first = props.indicators[0]
  const spec = zoneSpecOf(first)
  const thresholds = spec && first ? zoneThresholds(spec, first) : []
  const pw = priceWindow(props.price)
  const priceSeries = breakJumps(props.price)

  // 行序约定 = 图例顺序（tooltip 行序固定，禁止按数值跳动漂移）：
  // [收盘点位, 主线, 次要×n, 外档边界×2, 中位数, 带区×n(不入图例、tooltip 过滤)]
  const series: any[] = [
    {
      name: '收盘点位',
      type: 'line',
      xAxisIndex: 0,
      yAxisIndex: 0,
      data: priceSeries.data,
      showSymbol: false,
      connectNulls: false,
      z: 3,
      lineStyle: { width: 1.5, color: PRICE_COLOR },
      itemStyle: { color: PRICE_COLOR },
      emphasis: { focus: 'series', lineStyle: { width: 2.3 } },
      blur: { lineStyle: { opacity: 0.2 }, areaStyle: { opacity: 0.03 } },
      markPoint: {
        symbol: 'triangle',
        symbolSize: 7,
        silent: true,
        itemStyle: { color: token('--rich', '#ff4136') },
        label: { show: false },
        data: priceSeries.jumps.map((j) => ({ coord: [j.index, props.price[j.index]] })),
      },
      markLine: cursorMark(),
    },
  ]

  props.indicators.forEach((ind, i) => {
    const color = i === 0 ? PRIMARY_COLOR : SECONDARY_COLORS[(i - 1) % SECONDARY_COLORS.length]
    const width = i === 0 ? 1.8 : 1.2
    const name = props.labels[ind.expression] || ind.expression
    const last = lastValid(ind.values)
    series.push({
      name,
      type: 'line',
      xAxisIndex: 1,
      // 主指标用可见轴（琥珀刻度）；次要指标各给一条自己的轴，刻度同线色，
      // 量纲各用各的 extent，绝不硬凑同一根轴
      yAxisIndex: i === 0 ? 1 : i + 1,
      data: ind.values,
      showSymbol: false,
      connectNulls: false,
      z: i === 0 ? 9 : 7 + i,
      lineStyle: {
        width,
        color,
        type: 'solid',
        shadowBlur: 0,
        shadowColor: i === 0 ? PRIMARY_GLOW : 'transparent',
      },
      itemStyle: { color },
      emphasis: { focus: 'series', lineStyle: { width: width + 0.8 } },
      blur: { lineStyle: { opacity: 0.2 }, areaStyle: { opacity: 0.03 } },
      // 右端不再印常驻标签：会顶到右侧坐标刻度。当前值 + 档位放标题条右侧（headNow）。
      markLine: i === 0 ? cursorMark() : undefined,
    })
  })

  if (indSeriesCount && spec) {
    // 外档边界：只留 2 条（长虚线 1.3px），档位由图例标注，右端不印标签；
    // 内档（40/60）已并入带区，不再画线（requirement D3：砍线授权）。
    for (const e of spec.outer) {
      const raw = (first as any)[e.key] as (number | null)[] | undefined
      if (!raw) continue
      series.push({
        name: `${e.label} 分位`,
        type: 'line',
        xAxisIndex: 1,
        yAxisIndex: 1,
        data: maskEdges(raw, first.values),
        showSymbol: false,
        connectNulls: false,
        z: 2,
        lineStyle: { width: 1.2, color: edgeColorOf(e.key), type: [6, 4] },
        itemStyle: { color: edgeColorOf(e.key) },
        // 右端不印标签：档位已经在图例和右轴刻度里，再印就会和刻度叠在一起
        labelLayout: { hideOverlap: true },
        emphasis: { focus: 'series', lineStyle: { width: 2.1 } },
        blur: { lineStyle: { opacity: 0.2 } },
      })
    }
    const median = (first as any)[spec.medianKey] as (number | null)[] | undefined
    if (median) {
      series.push({
        name: '中位数',
        type: 'line',
        xAxisIndex: 1,
        yAxisIndex: 1,
        data: maskEdges(median, first.values),
        showSymbol: false,
        connectNulls: false,
        z: 2,
        lineStyle: { width: 1.1, color: MEDIAN_COLOR, type: [2, 4] },
        itemStyle: { color: MEDIAN_COLOR },
        labelLayout: { hideOverlap: true },
        emphasis: { focus: 'series', lineStyle: { width: 1.9 } },
        blur: { lineStyle: { opacity: 0.2 } },
      })
    }
  }

  const secCount = Math.max(0, indSeriesCount - 1)
  const axisShared: any = {
    type: 'category',
    data: props.dates,
    boundaryGap: false,
    axisLine: { lineStyle: { color: AXIS_LINE } },
    axisTick: { show: false },
    axisLabel: {
      color: AXIS_LABEL,
      fontSize: 11.5,
      hideOverlap: true,
      formatter: (v: string) => String(v).slice(0, 7),
    },
    splitLine: { show: false },
    axisPointer: { label: { show: false } },
  }


  return {
    animation: false,
    backgroundColor: 'transparent',
    axisPointer: { link: [{ xAxisIndex: 'all' }] },
    legend: indSeriesCount
      ? {
          data: legendData(),
          type: 'scroll',
          top: 4,
          left: 8,
          itemWidth: 26,
          itemHeight: 14,
          itemGap: 12,
          textStyle: { color: PRICE_COLOR, fontSize: 11.5 },
          inactiveColor: AXIS_LABEL_DIM,
        }
      : undefined,
    grid: [
      { left: 30, right: 62, top: indSeriesCount ? 34 : 14, height: indSeriesCount ? 106 : 118 },
      {
        left: 30,
        right: 72, // 右侧只留一根轴的位置（次要轴不再印刻度）
        top: 160,
        height: 212,
      },
    ],
    tooltip: {
      trigger: 'axis',
      axisPointer: {
        type: 'cross',
        lineStyle: { color: AXIS_LABEL_DIM, type: 'solid' },
        crossStyle: { color: AXIS_LABEL_DIM, type: 'solid' },
        label: { show: false },
      },
      backgroundColor: CHROME.panel,
      borderColor: CHROME.lineStrong,
      borderWidth: 1,
      padding: [8, 10],
      textStyle: { color: CHROME.text, fontSize: 12 },
      formatter: (params: any) => {
        const list = (Array.isArray(params) ? params : [params]).filter(
          (p: any) => !String(p.seriesName).startsWith('__zone'),
        )
        if (!list.length) return ''
        const head = `<div style="color:${AXIS_LABEL_DIM};margin-bottom:6px;font-family:ui-monospace,monospace">${list[0].axisValue}</div>`
        const rows = list.map((p: any) => {
          const isEdge = String(p.seriesName).includes('分位') || p.seriesName === '中位数'
          const v = p.value
          const text =
            v === null || v === undefined || Number.isNaN(Number(v))
              ? '—'
              : `${fmt(Number(v), 3)}`
          const isPrimary = p.seriesName === primaryLabel()
          let tag = ''
          if (isPrimary && !isEdge && v !== null && v !== undefined && !Number.isNaN(Number(v))) {
            // 红涨绿跌的语义色只出现在徽章里（D1 裁定），线条层不用
            const zone = zoneColorFor(Number(v), thresholds)
            tag = `<span style="margin-left:6px;padding:0 4px;border-radius:3px;font-size:10.5px;color:${zone};border:1px solid ${zone}55">${zoneLabel(Number(v), thresholds)}</span>`
          }
          const dash = dashOf(p.seriesName)
          const bar = `<span style="display:inline-block;width:14px;height:0;border-top:2px ${dash} ${p.color};margin-right:7px;vertical-align:middle"></span>`
          return `<div style="display:flex;gap:18px;justify-content:space-between;opacity:${
            isEdge ? 0.72 : 1
          };line-height:1.55"><span>${bar}${p.seriesName}${tag}</span><span style="font-family:ui-monospace,monospace;font-variant-numeric:tabular-nums">${text}</span></div>`
        })
        return head + rows.join('')
      },
    },
    xAxis: [
      { ...axisShared, gridIndex: 0, axisLabel: { show: false } },
      { ...axisShared, gridIndex: 1 },
    ],
    yAxis: [
      {
        type: 'value',
        gridIndex: 0,
        scale: true,
        position: 'right',
        axisLine: { show: false },
        axisTick: { show: false },
        axisLabel: { color: AXIS_LABEL, fontSize: 11.5 },
        name: '点位',
        nameLocation: 'end',
        nameGap: 8,
        nameTextStyle: { color: AXIS_LABEL_DIM, fontSize: 10, align: 'right' },
        splitLine: { show: false },
        splitNumber: 3,
        axisPointer: { show: false },
      },
      {
        type: 'value',
        gridIndex: 1,
        scale: true,
        position: 'right',
        axisLine: { show: false },
        axisTick: { show: false },
        // 主估值轴刻度 = 主线色（轴标签与线同色，比图例直观）
        axisLabel: {
          fontSize: indSeriesCount ? 11 : 11.5,
          color: PRIMARY_COLOR,
          margin: 8,
          formatter: (v: number) => fmt(v, 1),
        },
        splitLine: { lineStyle: { color: CHROME.line } },
        splitNumber: 4,
        axisPointer: { show: true, label: { show: false } },
      },
      // 次要指标：各自独立一根轴（量纲不同，绝不硬凑），但**不挂刻度数字**。
      // 原因：每根轴的刻度落在不同高度，同一行会并排印出 20.0 和 10.9 两个数，
      // 外面还套着 点位轴，右端整列全是数字，谁也不属于谁。
      // 次要线的当前值改在标题条右侧用同色数字给出（headItems）。
      ...props.indicators.slice(1).map((ind, i) => ({
        type: 'value' as const,
        gridIndex: 1,
        scale: true,
        position: 'right' as const,
        offset: 0,
        min: extent(ind.values)?.[0],
        max: extent(ind.values)?.[1],
        axisLine: { show: false },
        axisTick: { show: false },
        axisLabel: { show: false },
        splitLine: { show: false },
        splitNumber: 2,
        axisPointer: { show: false },
        name: '',
        _for: ind.expression,
        _slot: i + 1,
      })),
    ],
    dataZoom: [
      {
        type: 'inside',
        xAxisIndex: [0, 1],
        throttle: 40,
        // 关掉拖拽平移：拖拽留给「观察时点」，否则两个手势会打架
        moveOnMouseMove: false,
        zoomOnMouseWheel: true,
        moveOnMouseWheel: false,
      },
      {
        type: 'slider',
        xAxisIndex: [0, 1],
        height: 12,
        bottom: 4,
        borderColor: 'transparent',
        backgroundColor: 'transparent',
        // 缩放条：淡轨 + 略深的已选区间 + 两头小把手。之前是一块深灰实心条，
        // 亮色下看着像根滚动条/失效控件。
        fillerColor: 'transparent',
        handleIcon: 'path://M0 0 h5 v14 h-5 z',
        handleSize: '90%',
        handleStyle: { color: token('--text-3', '#4a4a4a'), borderWidth: 0 },
        moveHandleStyle: { color: token('--line-strong', '#9aa1aa') },
        moveHandleSize: 3,
        // 只留一条淡淡的缩略走势 + 两头把手，不铺色块——铺了就是一根滚动条
        dataBackground: {
          lineStyle: { color: token('--line-strong', '#9aa1aa'), width: 1 },
          areaStyle: { color: 'transparent' },
        },
        selectedDataBackground: {
          lineStyle: { color: token('--text-3', '#4a4a4a'), width: 1 },
          areaStyle: { color: 'transparent' },
        },
        textStyle: { color: AXIS_LABEL_DIM, fontSize: 11 },
      },
    ],
    series: indSeriesCount ? series : series.slice(0, 1),
  }

  function legendData(): any[] {
    const items: any[] = [
      { name: '收盘点位', icon: ICON.thinSolid },
    ]
    props.indicators.forEach((ind, i) => {
      const name = props.labels[ind.expression] || ind.expression
      items.push({ name, icon: i === 0 ? ICON.thickSolid : ICON.midSolid })
    })
    const spec = zoneSpecOf(props.indicators[0])
    if (spec) {
      for (const e of spec.outer) items.push({ name: `${e.label} 分位`, icon: ICON.longDash })
      if ((props.indicators[0] as any)[spec.medianKey]) {
        items.push({ name: '中位数', icon: ICON.dotted })
      }
    }
    return items
  }
}

/** 上一次渲染用的日期区间指纹：用来区分「只是光标动了」和「区间本身换了」。
    区间换了要回到全览；只是光标动（点线、拖动观察时点）必须保住用户框好的缩放。 */
let lastDateSig = ''

function dateSig(): string {
  const d = props.dates
  if (!d.length) return '0'
  return `${d.length}|${d[0]}|${d[d.length - 1]}`
}

function apply() {
  if (!chart) return
  const sig = dateSig()
  const sameRange = sig === lastDateSig
  const prevOpt: any = chart.getOption() || {}
  const opt: any = buildOption()

  // 数据/props 变化会整份重建 option（notMerge）；以下两种用户状态要带回去：
  // 1) 图例被点掉的线
  if (opt.legend) {
    const prev = prevOpt?.legend?.[0]?.selected
    if (prev && Object.keys(prev).length) {
      const sel: Record<string, boolean> = {}
      for (const item of opt.legend.data) sel[item.name] = prev[item.name] !== false
      opt.legend.selected = sel
    }
  }
  // 2) 时间轴缩放窗口（锁定）：不还原的话，点一下线（触发 cursor → 重绘）就跳回初始区间
  const prevZoom = Array.isArray(prevOpt?.dataZoom) ? prevOpt.dataZoom : []
  if (sameRange && prevZoom.length && Array.isArray(opt.dataZoom)) {
    opt.dataZoom = opt.dataZoom.map((z: any, i: number) => {
      const p = prevZoom[i]
      if (!p || p.start === undefined || p.end === undefined) return z
      // 全览状态不必特意还原（start 0 / end 100 与默认一致）
      if (p.start === 0 && p.end === 100) return z
      return { ...z, start: p.start, end: p.end }
    })
  }
  lastDateSig = sig
  chart.setOption(opt, true)
}

function attach() {
  if (!chart) return
  // 观察时点 = 鼠标指向的位置（悬停或拖动都行）
  chart.on('updateAxisPointer', (ev: any) => {
    const infos: any[] = ev?.axesInfo || []
    const hit = infos.find((i) => i.axisIndex === 1) || infos[0]
    const idx = Number(hit?.value)
    if (!Number.isFinite(idx)) return
    const date = props.dates[Math.max(0, Math.min(props.dates.length - 1, Math.round(idx)))]
    if (date) emit('cursor', date)
  })
  // 触摸/点击也定位（手机、触控板友好）
  chart.on('click', (params: any) => {
    const idx = Number(params?.dataIndex)
    const date = Number.isFinite(idx) ? props.dates[idx] : null
    if (date) emit('cursor', date)
  })
  // 主线是读图锚点，不允许通过图例关掉：点掉立即弹回
  chart.on('legendselectchanged', (params: any) => {
    const name = primaryLabel()
    if (params?.name === name && params.selected?.[name] === false) {
      chart?.dispatchAction({ type: 'legendSelect', name })
    }
  })
  // 调试用：控制台/测试脚本里可以直接摸 chart 实例（挂在各自容器上，多实例互不覆盖；
  // window.__etfChart 保留为最后一个挂载的实例，向后兼容）
  ;(el.value as any).__chart = chart
  ;(window as any).__etfChart = chart
}

// 主题切换：canvas 拿不到 CSS 继承，必须整份重画
function onThemeChange() {
  apply()
}

onMounted(() => {
  if (!el.value) return
  chart = echarts.init(el.value, undefined, { renderer: 'canvas' })
  apply()
  attach()
  observer = new ResizeObserver(() => chart?.resize())
  observer.observe(el.value)
  window.addEventListener('etfinvest:theme', onThemeChange)
})

onBeforeUnmount(() => {
  window.removeEventListener('etfinvest:theme', onThemeChange)
  observer?.disconnect()
  chart?.dispose()
  chart = null
})

watch(
  () => [props.dates, props.price, props.indicators, props.cursorDate],
  () => apply(),
  { deep: true },
)
</script>

<template>
  <div class="chart-wrap">
    <!-- 标题条在 chart-body 之外：loading 遮罩（.veil）只盖图，不盖标题 -->
    <header v-if="title || headNow" class="chart-head" :class="{ primary: tone === 'primary' }">
      <span class="ttl">{{ title }}</span>
      <span v-if="caption" class="cap">{{ caption }}</span>
      <span class="spacer"></span>
      <span v-for="it in headItems" :key="it.label" class="now">
        <i class="swatch" :style="{ background: it.color }"></i>
        <span class="now-label">{{ it.label }}</span>
        <b class="num">{{ it.value }}</b>
        <em v-if="it.zone" class="now-zone">{{ it.zone }}</em>
      </span>
    </header>
    <div class="chart-body">
      <div ref="el" class="chart"></div>
      <div v-if="loading" class="veil">计算中…</div>
      <div v-if="indicators.length && indicators[0].error" class="veil err">
        {{ indicators[0].error }}
      </div>
      <p class="chart-note">
      <span v-if="graphNotes" class="note-alert">{{ graphNotes }} · </span>
        <span v-if="indicators.length > 1">右端彩色刻度是各线自己的量纲 · </span>
        点击图例可隐藏对应线（主线除外）· 悬停高亮 · 悬停或拖动图内任意位置设定观察时点
      </p>
    </div>
  </div>
</template>

<style scoped>
.chart-wrap {
  position: relative;
}

/* veil/legend 的锚定面：从 chart-wrap 挪到 chart-body，几何关系与标题条加入前一致 */
.chart-body {
  position: relative;
}

.chart-head {
  display: flex;
  align-items: baseline;
  gap: 8px;
  padding: 0 2px 8px;
}

.chart-head .ttl {
  font-size: 12.5px;
  font-weight: 600;
  letter-spacing: 0.02em;
  color: var(--text);
  display: inline-flex;
  align-items: center;
  gap: 7px;
}

/* 角色色标点：琥珀=首屏结论，灰=深入工作台；色弱/灰度下靠位置+文案仍可辨 */
.chart-head .ttl::before {
  content: '';
  width: 8px;
  height: 8px;
  border-radius: 2px;
  background: var(--muted-2);
  flex: none;
}

.chart-head.primary .ttl::before {
  background: var(--accent);
}

.chart-head .cap {
  color: var(--muted-2);
  font-size: 11.5px;
}

.chart {
  width: 100%;
  height: 466px;
}

.veil {
  position: absolute;
  inset: 0 0 34px 0;
  display: grid;
  place-items: center;
  background: rgba(11, 15, 20, 0.6);
  color: var(--muted);
  border-radius: 8px;
}

.veil.err {
  color: var(--rich);
  font-size: 13px;
}

.chart-head .spacer {
  flex: 1 1 auto;
}

.chart-head .now {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  font-size: var(--fs-small);
  color: var(--text);
  white-space: nowrap;
}

.chart-head .now + .now {
  margin-left: 14px;
  padding-left: 14px;
  border-left: 1px solid var(--line);
}

/* 小色块 = 该线颜色：不用在图例和数字之间来回找 */
.chart-head .swatch {
  width: 12px;
  height: 3px;
  border-radius: 1px;
  flex: none;
}

.chart-head .now-label {
  color: var(--text-2);
}

.chart-head .now-zone {
  font-style: normal;
  font-size: var(--fs-micro);
  padding: 0 4px;
  border: 1px solid currentColor;
  border-radius: 3px;
  color: var(--accent);
}

.note-alert {
  color: var(--text-2);
}

.chart-note {
  margin: 6px 2px 0;
  font-size: 12px;
  line-height: 1.5;
  color: var(--text-3);
}

.spacer {
  flex: 1;
}

.hint {
  color: var(--muted-2);
  font-size: 11.5px;
}
</style>
