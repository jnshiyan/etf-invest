<script setup lang="ts">
/**
 * 图表：上面价格、下面单指标。
 *
 * 可读性的几条硬规则（都是踩过的坑）：
 * - 只允许两条 Y 轴：价格一条、当前口径一条。多指标对比时次要指标各自隐藏轴，
 *   并且用不同线型区分，不再靠"位置差不多高"骗人。
 * - 分位线不再是一条低透明虚线：四档边界各一种颜色、各自进图例、右端直接标出档位，
 *   悬停也能在 tooltip 里逐条读到，图层不再需要一行小字解释。
 * - 价格轴按 1%~99% 分位裁剪，脏点（如 000827 的 18 倍跳变）不会再把正常区间压成一条线；
 *   越界的点仍然出现在 tooltip 里，并在角上标明有多少个点被裁掉。
 * - 网格只留极淡的水平线，避免和分位线抢注意力。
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

const PRICE_COLOR = '#7f97ae'
// 主线是全图唯一的高亮对象：近白，比任何参考线都亮；原来用琥珀色，和 60% 分位线撞成一片
const PRIMARY_COLOR = '#eef4fb'
const PRIMARY_GLOW = 'rgba(255,196,107,0.30)'
const MEDIAN_COLOR = '#8496a8'
const PALETTE = ['#eef4fb', '#57a7ff', '#b98cff', '#4ec9b0']

// 五档边界只分两组：低区绿、高区红，再靠实线/虚线区分谁是谁。
// 之前是绿/黄绿/橙/红四色，其中橙和黄绿跟琥珀色主线糊在一起——线越多越要少用颜色。
const LOW_GREEN = '#45b184' // 低区外边界（p20）
const LOW_GREEN_DIM = '#2b7f5c' // 低区内边界（p40）：同色压暗一档，实/虚之外再多一层区分
const HIGH_RED = '#d2644a' // 高区外边界（p80）
const HIGH_RED_DIM = '#9c4530' // 高区内边界（p60）
const ZONE_EDGES5 = [
  { key: 'p20', color: LOW_GREEN, label: '20%', dash: 'solid' },
  { key: 'p40', color: LOW_GREEN_DIM, label: '40%', dash: 'dashed' },
  { key: 'p60', color: HIGH_RED_DIM, label: '60%', dash: 'dashed' },
  { key: 'p80', color: HIGH_RED, label: '80%', dash: 'solid' },
]
const ZONE_EDGES3 = [
  { key: 'p30', color: LOW_GREEN, label: '30%', dash: 'solid' },
  { key: 'p70', color: HIGH_RED, label: '70%', dash: 'solid' },
]
const ZONE_TINT = ['#3fa476', '#57b487', '#7e8d9c', '#cf7358', '#c2563f']

function edgesOf(ind?: IndicatorSeries) {
  if (!ind) return []
  if ((ind as any).p20) return ZONE_EDGES5
  if ((ind as any).p30) return ZONE_EDGES3
  return []
}

const legendEdges = computed(() => {
  const first = props.indicators[0]
  if (!first) return []
  if ((first as any).p20) return ZONE_EDGES5
  if ((first as any).p30) return ZONE_EDGES3
  return []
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

/** 源序列缺失处不画分位线：否则稀疏年份的滚动分位会连成一排竖梯子。 */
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

/** 最后一个有效值：用来给 Y 轴刻度按档位着色、给「今日阈值」定档。 */
function lastValid(values: (number | null)[]): number | null {
  for (let i = values.length - 1; i >= 0; i -= 1) {
    const v = values[i]
    if (v !== null && v !== undefined && Number.isFinite(Number(v))) return Number(v)
  }
  return null
}

/** 站在最后一天看四档边界，据此把 Y 轴刻度染成五档色。 */
function zoneThresholds(ind?: IndicatorSeries): number[] {
  const edges = edgesOf(ind)
  const out: number[] = []
  for (const e of edges) {
    const v = lastValid((ind as any)[e.key] as (number | null)[])
    if (v !== null) out.push(v)
  }
  return out.sort((a, b) => a - b)
}

/** 当前值落在五档中的哪一档（阈值取当前窗口最后一天的 p20/p40/p60/p80）。 */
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
  let idx = 0
  while (idx < thresholds.length && value > thresholds[idx]) idx += 1
  return ZONE_TINT[Math.min(idx, ZONE_TINT.length - 1)]
}

/** 图例/tooltip 里的线型要和图上一致，否则同色两线还是分不清 */
/** 图例色块：虚线用渐变画（border-style: dashed 在 22px 上几乎看不出空隙） */
function swatchStyle(e: { color: string; dash: string }) {
  if (e.dash === 'dashed') {
    return { background: `repeating-linear-gradient(90deg, ${e.color} 0 5px, transparent 5px 9px)` }
  }
  return { borderTopColor: e.color }
}

function dashOf(name: string): string {
  if (name === '中位数') return 'dotted'
  if (name === '20% 分位' || name === '80% 分位' || name === '30% 分位' || name === '70% 分位') return 'solid'
  if (name === '40% 分位' || name === '60% 分位') return 'dashed'
  return 'solid'
}

function cursorMark() {
  if (!props.cursorDate) return undefined
  return {
    symbol: ['none', 'none'],
    silent: true,
    animation: false,
    lineStyle: { color: '#7fb4ff', width: 1.1, type: 'dashed', opacity: 0.9 },
    label: { show: false },
    data: [{ xAxis: props.cursorDate }],
  }
}

function buildOption(): echarts.EChartsOption {
  const indSeriesCount = props.indicators.length
  const first = props.indicators[0]
  const edges = edgesOf(first)
  const thresholds = zoneThresholds(first)
  const pw = priceWindow(props.price)
  const priceSeries = breakJumps(props.price)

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
      lineStyle: { width: 1.5, color: PRICE_COLOR, opacity: 0.9 },
      markPoint: {
        symbol: 'triangle',
        symbolSize: 7,
        silent: true,
        itemStyle: { color: '#d0614f' },
        label: { show: false },
        data: priceSeries.jumps.map((j) => ({ coord: [j.index, props.price[j.index]] })),
      },
      areaStyle: {
        color: {
          type: 'linear',
          x: 0,
          y: 0,
          x2: 0,
          y2: 1,
          colorStops: [
            { offset: 0, color: 'rgba(147,168,189,0.16)' },
            { offset: 1, color: 'rgba(147,168,189,0)' },
          ],
        },
      },
      markLine: cursorMark(),
    },
  ]

  if (indSeriesCount) {
    // 分位边界：四种颜色 + 右端直接标档位（这就是「五档标尺」，不需要额外图例说明）
    for (const e of edges) {
      const raw = (first as any)[e.key] as (number | null)[]
      if (!raw) continue
      const data = maskEdges(raw, first.values)
      series.push({
        name: `${e.label} 分位`,
        type: 'line',
        xAxisIndex: 1,
        yAxisIndex: 1,
        data,
        showSymbol: false,
        connectNulls: false,
        z: 2,
        lineStyle: {
          width: e.dash === 'dashed' ? 1.2 : 1.3,
          color: e.color,
          type: e.dash === 'dashed' ? [6, 3] : 'solid',
          opacity: e.dash === 'dashed' ? 0.78 : 0.88,
        },
        itemStyle: { color: e.color },
        emphasis: { disabled: true },
      })
    }
    if ((first as any).p50) {
      series.push({
        name: '中位数',
        type: 'line',
        xAxisIndex: 1,
        yAxisIndex: 1,
        data: maskEdges((first as any).p50, first.values),
        showSymbol: false,
        connectNulls: false,
        z: 2,
        lineStyle: { width: 1.1, color: MEDIAN_COLOR, type: [1, 2], opacity: 0.7 },
        itemStyle: { color: MEDIAN_COLOR },
        emphasis: { disabled: true },
      })
    }
  }

  props.indicators.forEach((ind, i) => {
    const color = PALETTE[i % PALETTE.length]
    series.push({
      name: props.labels[ind.expression] || ind.expression,
      type: 'line',
      xAxisIndex: 1,
      // 主指标用可见轴；次要指标各给一条隐藏轴，靠线型区分，不再靠"看起来一样高"
      yAxisIndex: i === 0 ? 1 : i + 1,
      data: ind.values,
      showSymbol: false,
      connectNulls: false,
      z: 6 + i,
      lineStyle: {
        width: i === 0 ? 2.2 : 1.2,
        color,
        type: i === 0 ? 'solid' : i === 1 ? 'dashed' : 'dotted',
        opacity: i === 0 ? 1 : 0.34,
        shadowBlur: i === 0 ? 8 : 0,
        shadowColor: i === 0 ? PRIMARY_GLOW : 'transparent',
      },
      areaStyle:
        i === 0
          ? {
              color: {
                type: 'linear',
                x: 0,
                y: 0,
                x2: 0,
                y2: 1,
                colorStops: [
                  { offset: 0, color: 'rgba(232,240,250,0.13)' },
                  { offset: 1, color: 'rgba(232,240,250,0)' },
                ],
              },
            }
          : undefined,
      itemStyle: { color },
      emphasis: { disabled: true },
      markLine: i === 0 ? cursorMark() : undefined,
    })
  })

  const axisShared: any = {
    type: 'category',
    data: props.dates,
    boundaryGap: false,
    axisLine: { lineStyle: { color: '#243040' } },
    axisTick: { show: false },
    axisLabel: {
      color: '#8494a5',
      fontSize: 10.5,
      hideOverlap: true,
      formatter: (v: string) => String(v).slice(0, 7),
    },
    splitLine: { show: false },
    axisPointer: { label: { show: false } },
  }

  const notes: string[] = []
  if (pw.clipped) notes.push(`价格轴裁剪 ${pw.clipped} 点`)
  if (priceSeries.jumps.length) notes.push(`${priceSeries.jumps.length} 个跳变点已断开（红三角）`)
  const clippedNote = notes.length
    ? {
        type: 'text',
        right: 64,
        top: 14,
        silent: true,
        style: {
          text: notes.join(' · '),
          fill: '#7d8b99',
          fontSize: 10,
        },
        z: 10,
      }
    : null

  return {
    animation: false,
    backgroundColor: 'transparent',
    axisPointer: { link: [{ xAxisIndex: 'all' }] },
    grid: [
      { left: 30, right: 62, top: 12, height: 118 },
      { left: 30, right: 62, top: 156, height: 214 },
    ],
    graphic: clippedNote ? [clippedNote] : [],
    tooltip: {
      trigger: 'axis',
      axisPointer: { type: 'line', lineStyle: { color: '#54677c', type: 'solid' } },
      backgroundColor: 'rgba(15,21,29,0.97)',
      borderColor: '#2a3849',
      borderWidth: 1,
      padding: [8, 10],
      textStyle: { color: '#e9eff6', fontSize: 12 },
      formatter: (params: any) => {
        const list = Array.isArray(params) ? params : [params]
        if (!list.length) return ''
        const head = `<div style="color:#8494a5;margin-bottom:6px;font-family:ui-monospace,monospace">${list[0].axisValue}</div>`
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
        axisLabel: { color: '#7d8b99', fontSize: 10.5 },
        splitLine: { show: false },
        splitNumber: 3,
      },
      {
        type: 'value',
        gridIndex: 1,
        scale: true,
        position: 'right',
        axisLine: { show: false },
        axisTick: { show: false },
        axisLabel: { fontSize: 10.5, color: '#9fb0c0', margin: 8 },
        splitLine: { lineStyle: { color: 'rgba(36,48,64,0.55)' } },
        splitNumber: 4,
      },
      // 次要指标：各按自身量纲铺满，刻度数字隐藏（线型已区分），避免右侧堆三条轴
      ...props.indicators.slice(1).map((ind, i) => ({
        type: 'value' as const,
        gridIndex: 1,
        scale: true,
        position: 'right' as const,
        min: extent(ind.values)?.[0],
        max: extent(ind.values)?.[1],
        axisLine: { show: false },
        axisTick: { show: false },
        axisLabel: { show: false },
        splitLine: { show: false },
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
        height: 14,
        bottom: 2,
        borderColor: 'transparent',
        backgroundColor: '#0f151d',
        fillerColor: 'rgba(255,196,107,0.10)',
        handleStyle: { color: '#3a5069' },
        moveHandleStyle: { color: '#3a5069' },
        dataBackground: { lineStyle: { color: '#243040' }, areaStyle: { color: '#161f2a' } },
        selectedDataBackground: { lineStyle: { color: '#4a6c8f' }, areaStyle: { color: '#2a3d52' } },
        textStyle: { color: '#7d8b99', fontSize: 10 },
      },
    ],
    series: indSeriesCount ? series : series.slice(0, 1),
  }
}

function apply() {
  if (!chart) return
  chart.setOption(buildOption(), true)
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
  // 调试用：控制台里可以直接摸 chart 实例
  ;(window as any).__etfChart = chart
}

onMounted(() => {
  if (!el.value) return
  chart = echarts.init(el.value, undefined, { renderer: 'canvas' })
  apply()
  attach()
  observer = new ResizeObserver(() => chart?.resize())
  observer.observe(el.value)
})

onBeforeUnmount(() => {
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
    <header v-if="title" class="chart-head" :class="{ primary: tone === 'primary' }">
      <span class="ttl">{{ title }}</span>
      <span v-if="caption" class="cap">{{ caption }}</span>
    </header>
    <div class="chart-body">
      <div ref="el" class="chart"></div>
      <div v-if="loading" class="veil">计算中…</div>
      <div v-if="indicators.length && indicators[0].error" class="veil err">
        {{ indicators[0].error }}
      </div>
      <div class="legend">
        <span class="item">
          <span class="bar solid" :style="{ background: '#93a8bd' }"></span>收盘点位
        </span>
        <span v-for="(ind, i) in indicators" :key="ind.expression" class="item">
          <span
            class="bar"
            :class="i === 0 ? 'solid thick' : i === 1 ? 'dashed' : 'dotted'"
            :style="i === 0 ? { background: PRIMARY_COLOR } : { borderTopColor: ['#eef4fb', '#57a7ff', '#b98cff', '#4ec9b0'][i % 4] }"
          ></span>
          {{ labels[ind.expression] || ind.expression }}
        </span>
        <span v-for="e in legendEdges" :key="e.label" class="item">
          <span class="bar wide" :class="{ grad: e.dash === 'dashed' }" :style="swatchStyle(e)"></span>
          {{ e.label }} 分位
        </span>
        <span v-if="indicators[0]?.p50" class="item">
          <span class="bar wide dotted" :style="{ borderTopColor: MEDIAN_COLOR }"></span>中位数
        </span>
        <span v-if="indicators.length > 1" class="hint">次要指标各按自身量纲铺满 · 只比形状</span>
        <span class="spacer"></span>
        <span class="hint">悬停或拖动图内任意位置设定观察时点</span>
      </div>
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
  height: 452px;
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
  color: #ffb3ad;
  font-size: 13px;
}

.legend {
  display: flex;
  align-items: center;
  gap: 8px;
  color: var(--muted);
  font-size: 12px;
  padding: 6px 2px 0;
  flex-wrap: wrap;
}

.item {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  margin-right: 6px;
}

.bar {
  display: inline-block;
  width: 16px;
  height: 0;
  border-top: 2px solid transparent;
  border-radius: 1px;
}

.bar.solid {
  height: 3px;
  border-radius: 2px;
}

.bar.thick {
  height: 4px;
}

.bar.wide {
  width: 22px;
  border-top-width: 2px;
}

.bar.dashed {
  border-top-style: dashed;
}

.bar.grad {
  height: 2px;
  border-top: none;
  border-radius: 1px;
}

.bar.dotted {
  border-top-style: dotted;
  border-top-width: 2px;
}

.spacer {
  flex: 1;
}

.hint {
  color: var(--muted-2);
  font-size: 11.5px;
}
</style>
