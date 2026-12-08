<script setup lang="ts">
import * as echarts from 'echarts'
import { onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { fmt, type IndicatorSeries } from '../api'

const props = defineProps<{
  dates: string[]
  price: (number | null)[]
  indicators: IndicatorSeries[]
  labels: Record<string, string>
  cursorDate: string | null
  windowLabel: string
  loading?: boolean
}>()

const emit = defineEmits<{ (e: 'cursor', date: string): void }>()

const el = ref<HTMLDivElement | null>(null)
let chart: echarts.ECharts | null = null
let observer: ResizeObserver | null = null

const PALETTE = ['#e0a458', '#57a7ff', '#b98cff', '#4ec9b0']

function primaryLabel(): string {
  const p = props.indicators[0]
  return p ? props.labels[p.expression] || p.expression : '指标'
}

function extent(values: (number | null)[]): [number, number] | undefined {
  let lo = Infinity
  let hi = -Infinity
  for (const v of values) {
    if (v === null || v === undefined || Number.isNaN(v)) continue
    if (v < lo) lo = v
    if (v > hi) hi = v
  }
  if (!Number.isFinite(lo) || !Number.isFinite(hi)) return undefined
  const pad = (hi - lo) * 0.08 || Math.abs(hi) * 0.05 || 1
  return [lo - pad, hi + pad]
}

function cursorMark() {
  if (!props.cursorDate) return undefined
  return {
    symbol: ['none', 'none'],
    silent: true,
    animation: false,
    lineStyle: { color: '#57a7ff', width: 1.1, type: 'dashed', opacity: 0.85 },
    label: { show: false },
    data: [{ xAxis: props.cursorDate }],
  }
}

function buildOption(): echarts.EChartsOption {
  const priceY = extent(props.price)
  const indSeriesCount = props.indicators.length
  const first = props.indicators[0]

  const series: any[] = [
    {
      name: '收盘点位',
      type: 'line',
      xAxisIndex: 0,
      yAxisIndex: 0,
      data: props.price,
      showSymbol: false,
      connectNulls: false,
      z: 2,
      lineStyle: { width: 1.1, color: '#6d7f92' },
      areaStyle: {
        color: {
          type: 'linear',
          x: 0,
          y: 0,
          x2: 0,
          y2: 1,
          colorStops: [
            { offset: 0, color: 'rgba(109,127,146,0.18)' },
            { offset: 1, color: 'rgba(109,127,146,0)' },
          ],
        },
      },
      markLine: cursorMark(),
    },
  ]

  props.indicators.forEach((ind, i) => {
    const color = PALETTE[i % PALETTE.length]
    if (i === 0) {
      // 分位带（同一窗口的 30% / 70% 分位）
      if (ind.p70) {
        series.push({
          name: '70% 分位',
          type: 'line',
          xAxisIndex: 1,
          yAxisIndex: 1,
          data: ind.p70,
          showSymbol: false,
          silent: true,
          z: 1,
          lineStyle: { width: 1, color, type: 'dashed', opacity: 0.32 },
        })
      }
      if (ind.p30) {
        series.push({
          name: '30% 分位',
          type: 'line',
          xAxisIndex: 1,
          yAxisIndex: 1,
          data: ind.p30,
          showSymbol: false,
          silent: true,
          z: 1,
          lineStyle: { width: 1, color, type: 'dashed', opacity: 0.32 },
        })
      }
      if (ind.p50) {
        series.push({
          name: '中位数',
          type: 'line',
          xAxisIndex: 1,
          yAxisIndex: 1,
          data: ind.p50,
          showSymbol: false,
          silent: true,
          z: 1,
          lineStyle: { width: 1, color, type: 'dotted', opacity: 0.45 },
        })
      }
    }
    series.push({
      name: props.labels[ind.expression] || ind.expression,
      type: 'line',
      xAxisIndex: 1,
      yAxisIndex: 1 + i,
      data: ind.values,
      showSymbol: false,
      connectNulls: false,
      z: 4 + i,
      lineStyle: { width: 1.8, color },
      emphasis: { disabled: true },
      markLine: i === 0 ? cursorMark() : undefined,
    })
  })

  const shared: any = {
    type: 'category',
    data: props.dates,
    boundaryGap: false,
    axisLine: { lineStyle: { color: '#1f2a37' } },
    axisTick: { show: false },
    axisLabel: { color: '#5d6b7a', fontSize: 10.5, hideOverlap: true, formatter: (v: string) => String(v).slice(0, 7) },
    splitLine: { show: false },
    axisPointer: { label: { show: false } },
  }

  return {
    animation: false,
    backgroundColor: 'transparent',
    axisPointer: { link: [{ xAxisIndex: 'all' }] },
    grid: [
      { left: 10, right: 62, top: 12, height: 94 },
      { left: 10, right: 62, top: 136, height: 176 },
    ],
    tooltip: {
      trigger: 'axis',
      axisPointer: { type: 'line', lineStyle: { color: '#3c4c5f', type: 'solid' } },
      backgroundColor: 'rgba(17,23,33,0.97)',
      borderColor: '#243040',
      textStyle: { color: '#e4ebf2', fontSize: 12 },
      formatter: (params: any) => {
        const list = Array.isArray(params) ? params : [params]
        if (!list.length) return ''
        const head = `<div style="color:#8494a5;margin-bottom:5px;font-family:ui-monospace,monospace">${list[0].axisValue}</div>`
        const rows = list
          .filter((p: any) => p.value !== null && p.value !== undefined)
          .map((p: any) => {
            const dot = `<span style="display:inline-block;width:7px;height:7px;border-radius:2px;background:${p.color};margin-right:7px;opacity:${p.seriesName.includes('分位') ? 0.45 : 1}"></span>`
            const dim = p.seriesName.includes('分位') || p.seriesName === '中位数' ? 0.6 : 1
            return `<div style="display:flex;gap:14px;justify-content:space-between;opacity:${dim}"><span>${dot}${p.seriesName}</span><span style="font-family:ui-monospace,monospace;font-variant-numeric:tabular-nums">${fmt(p.value, 3)}</span></div>`
          })
        return head + rows.join('')
      },
    },
    xAxis: [
      { ...shared, gridIndex: 0, axisLabel: { show: false } },
      { ...shared, gridIndex: 1 },
    ],
    yAxis: [
      {
        type: 'value',
        gridIndex: 0,
        min: priceY?.[0],
        max: priceY?.[1],
        position: 'right',
        axisLine: { show: false },
        axisTick: { show: false },
        axisLabel: { color: '#5d6b7a', fontSize: 10.5 },
        splitLine: { show: false },
        name: '点位',
        nameTextStyle: { color: '#5d6b7a', fontSize: 10.5, align: 'left', padding: [0, 0, 0, -40] },
      },
      {
        type: 'value',
        gridIndex: 1,
        scale: true,
        position: 'right',
        name: primaryLabel(),
        nameTextStyle: { color: '#e0a458', fontSize: 11, align: 'right' },
        axisLine: { show: false },
        axisTick: { show: false },
        axisLabel: { color: '#a98a5c', fontSize: 10.5 },
        splitLine: { lineStyle: { color: 'rgba(31,42,55,0.8)' } },
      },
      // 第 2..n 个指标各给一条隐藏轴：各按自身量纲铺满，刻度数字交给卡片
      ...props.indicators.slice(1).map((ind, i) => ({
        type: 'value' as const,
        gridIndex: 1,
        scale: true,
        position: 'right' as const,
        offset: 0,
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
        fillerColor: 'rgba(224,164,88,0.09)',
        handleStyle: { color: '#33475e' },
        moveHandleStyle: { color: '#33475e' },
        dataBackground: { lineStyle: { color: '#243040' }, areaStyle: { color: '#1a2431' } },
        selectedDataBackground: { lineStyle: { color: '#3e5b7a' }, areaStyle: { color: '#2a3d52' } },
        textStyle: { color: '#5d6b7a', fontSize: 10 },
      },
    ],
    series: indSeriesCount ? series : series.slice(0, 1),
  }
}

function apply() {
  if (!chart) return
  chart.setOption(buildOption(), true)
}

function moveFromPixel(px: number) {
  if (!chart || props.dates.length === 0) return
  const converted = chart.convertFromPixel({ xAxisIndex: 1 }, [px, 0]) as number[]
  if (!converted || converted.length === 0) return
  const idx = Math.max(0, Math.min(props.dates.length - 1, Math.round(Number(converted[0]))))
  const date = props.dates[idx]
  if (date) emit('cursor', date)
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
    <div ref="el" class="chart"></div>
    <div v-if="loading" class="veil">计算中…</div>
    <div v-if="indicators.length && indicators[0].error" class="veil err">
      {{ indicators[0].error }}
    </div>
    <div class="legend tiny">
      <span class="item"><span class="key price"></span>点位</span>
      <span v-for="(ind, i) in indicators" :key="ind.expression" class="item">
        <span class="key" :style="{ background: ['#e0a458', '#57a7ff', '#b98cff', '#4ec9b0'][i % 4] }"></span>
        {{ labels[ind.expression] || ind.expression }}
      </span>
      <span class="spacer"></span>
      <span>虚线 = 同一窗口的 30% / 70% 分位 · 悬停或拖拽图内任意位置设定观察时点</span>
    </div>
  </div>
</template>

<style scoped>
.chart-wrap {
  position: relative;
}

.chart {
  width: 100%;
  height: 388px;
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
  gap: 6px;
  color: var(--muted-2);
  padding: 4px 2px 0;
  flex-wrap: wrap;
}

.item {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  margin-right: 10px;
}

.key {
  display: inline-block;
  width: 9px;
  height: 3px;
  border-radius: 2px;
}

.key.price {
  background: #6d7f92;
}

.spacer {
  flex: 1;
}
</style>
