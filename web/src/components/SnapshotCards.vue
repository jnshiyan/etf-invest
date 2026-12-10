<script setup lang="ts">
/**
 * 首屏指标带：当前值 / 近 N 年百分位 / 成立以来百分位，三段并排、同一条基线上。
 *
 * 原来是三张各自描边的卡片——三块同样的边框把一屏切得很碎，读起来像三个独立页面。
 * 现在合成一条带：一面板、竖线分隔、数字对齐；百分位下面是 0~100 的语义尺
 * （左便宜→右贵）+ 当前位指针，先看位置再看数字。
 */
import { computed } from 'vue'
import { fmt, type Overview } from '../api'

const props = defineProps<{ overview: Overview | null; loading?: boolean }>()

const view = computed(() => {
  const o = props.overview
  if (!o || !o.ok) return null
  const w = o.percentiles?.window
  const a = o.percentiles?.all
  return {
    value: o.value,
    label: o.label,
    metric: o.metric,
    lastDate: o.last_date,
    windowLabel: w?.ok ? windowName(w.window) : '',
    pctWindow: w?.ok ? w.percentile : undefined,
    pctAll: a?.ok ? a.percentile : undefined,
    windowStart: w?.window_start,
    allStart: a?.window_start,
    allDays: a?.window_days,
    days: w?.window_days,
    staleDays: o.stale_days,
    valuationLastDate: o.valuation_last_date,
    errorW: w?.ok ? '' : w?.error || '样本不足',
    errorA: a?.ok ? '' : a?.error || '样本不足',
  }
})

function windowName(key?: string): string {
  if (!key) return ''
  const map: Record<string, string> = { '1y': '1 年', '3y': '3 年', '5y': '5 年', '10y': '10 年', all: '成立以来' }
  return map[key] || key
}

/** 五档：<20 / 20-40 / 40-60 / 60-80 / >80 */
function zoneClass(pct?: number): string {
  if (pct === undefined) return 'unknown'
  if (pct <= 0.2) return 'z1'
  if (pct <= 0.4) return 'z2'
  if (pct <= 0.6) return 'z3'
  if (pct <= 0.8) return 'z4'
  return 'z5'
}

function pctText(pct?: number): string {
  return pct === undefined ? '—' : `${(pct * 100).toFixed(2)}%`
}

function zoneText(pct?: number): string {
  if (pct === undefined) return ''
  if (pct <= 0.2) return '过低'
  if (pct <= 0.4) return '偏低'
  if (pct <= 0.6) return '适中'
  if (pct <= 0.8) return '偏高'
  return '过高'
}
</script>

<template>
  <section class="band">
    <div class="cell value">
      <div class="label">{{ view?.label || '当前值' }}</div>
      <div v-if="loading && !view" class="hero muted">计算中…</div>
      <template v-else-if="view">
        <div class="hero num">{{ fmt(view.value) }}</div>
        <div class="sub">
          更新至 <span class="num">{{ view.lastDate }}</span>
          <span v-if="view.staleDays !== null && view.staleDays !== undefined && view.staleDays > 2" class="warn">
            · 锚点 {{ view.valuationLastDate }}（{{ view.staleDays }} 天前）
          </span>
        </div>
      </template>
      <div v-else class="sub">该口径暂无数据</div>
    </div>

    <div class="cell pct">
      <div class="label">近{{ view?.windowLabel || '5 年' }}百分位</div>
      <div v-if="view" class="mid num" :class="zoneClass(view.pctWindow)">
        {{ pctText(view.pctWindow) }}
        <span class="zone">{{ zoneText(view.pctWindow) }}</span>
      </div>
      <div v-if="view" class="track" :class="zoneClass(view.pctWindow)">
        <i v-for="t in [20, 40, 60, 80]" :key="t" class="tick" :style="{ left: `${t}%` }"></i>
        <b v-if="view.pctWindow !== undefined" class="marker" :style="{ left: `${(view.pctWindow ?? 0) * 100}%` }"></b>
      </div>
      <div v-if="view" class="sub">{{ view.errorW || `样本 ${view.days} 日 · 自 ${view.windowStart}` }}</div>
      <div v-else class="sub">—</div>
    </div>

    <div class="cell pct">
      <div class="label">成立以来百分位</div>
      <div v-if="view" class="mid num" :class="zoneClass(view.pctAll)">
        {{ pctText(view.pctAll) }}
        <span class="zone">{{ zoneText(view.pctAll) }}</span>
      </div>
      <div v-if="view" class="track" :class="zoneClass(view.pctAll)">
        <i v-for="t in [20, 40, 60, 80]" :key="t" class="tick" :style="{ left: `${t}%` }"></i>
        <b v-if="view.pctAll !== undefined" class="marker" :style="{ left: `${(view.pctAll ?? 0) * 100}%` }"></b>
      </div>
      <div v-if="view" class="sub">{{ view.errorA || (view.allStart ? `样本 ${view.allDays} 日 · 自 ${view.allStart}` : '全历史样本') }}</div>
      <div v-else class="sub">—</div>
    </div>
  </section>
</template>

<style scoped>
/* 一条带，不是三张卡：一面板 + 竖线分隔 + 同一基线 */
.band {
  display: grid;
  grid-template-columns: 0.95fr 1.25fr 1.25fr;
  background: var(--bg-panel);
  border: 1px solid var(--line);
  border-radius: var(--r-md);
  overflow: hidden;
}

.cell {
  padding: 9px 14px 10px;
  display: flex;
  flex-direction: column;
  gap: 3px;
  min-width: 0;
}

.cell + .cell {
  border-left: 1px solid var(--line-soft);
}

.label {
  font-size: var(--fs-micro);
  color: var(--text-3);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.hero {
  font-size: var(--fs-hero);
  line-height: 1.1;
  font-weight: 600;
  letter-spacing: -0.015em;
}

.mid {
  font-size: var(--fs-title);
  line-height: 1.2;
  font-weight: 600;
  display: flex;
  align-items: baseline;
  gap: 7px;
}

.mid .zone {
  font-size: var(--fs-micro);
  font-weight: 500;
  padding: 1px 5px;
  border-radius: 3px;
  border: 1px solid currentColor;
  opacity: 0.9;
}

.mid.z1,
.mid.z2 {
  color: var(--cheap);
}

.mid.z3 {
  color: var(--text);
}

.mid.z4,
.mid.z5 {
  color: var(--rich);
}

.sub {
  font-size: var(--fs-micro);
  color: var(--text-3);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

/* 语义尺：左便宜（蓝绿）→ 中中性 → 右贵（暖红），不做彩虹分段 */
.track {
  position: relative;
  height: 5px;
  border-radius: 3px;
  margin: 3px 0 1px;
  background: linear-gradient(
    90deg,
    var(--cheap) 0%,
    color-mix(in srgb, var(--cheap) 55%, var(--line-strong)) 22%,
    var(--line-strong) 50%,
    color-mix(in srgb, var(--rich) 55%, var(--line-strong)) 78%,
    var(--rich) 100%
  );
  opacity: 0.8;
}

.track .tick {
  position: absolute;
  top: 0;
  bottom: 0;
  width: 1px;
  background: color-mix(in srgb, var(--bg-panel) 65%, transparent);
}

/* 当前位指针：色带是"尺"，这条线是"你在哪"；没有它色带只是装饰 */
.track .marker {
  position: absolute;
  top: -3px;
  bottom: -3px;
  width: 2px;
  margin-left: -1px;
  border-radius: 1px;
  background: var(--text);
  box-shadow: 0 0 0 2px var(--bg-panel);
}

.warn {
  color: var(--warn);
}
</style>
