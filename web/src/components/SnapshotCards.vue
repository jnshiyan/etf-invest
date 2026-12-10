<script setup lang="ts">
/**
 * 首屏三格：当前值 / 近 N 年百分位 / 成立以来百分位。
 *
 * 每个百分位下面画一条 0~100 的细条，用五档色标出当前位置，
 * 「偏高还是偏低」一眼可见，不必先读数字再换算。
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
  <section class="cards">
    <div class="card value">
      <div class="label">{{ view?.label || '当前值' }}</div>
      <div v-if="loading && !view" class="big muted">计算中…</div>
      <template v-else-if="view">
        <div class="big num">{{ fmt(view.value) }}</div>
        <div class="tiny muted">
          更新至 <span class="num">{{ view.lastDate }}</span>
          <span v-if="view.staleDays !== null && view.staleDays !== undefined && view.staleDays > 2" class="warn">
            · 估值锚点 {{ view.valuationLastDate }}（{{ view.staleDays }} 天前）
          </span>
        </div>
      </template>
      <div v-else class="tiny muted">该口径暂无数据</div>
    </div>

    <div class="card">
      <div class="label">近{{ view?.windowLabel || '5 年' }}百分位</div>
      <div v-if="view" class="big num" :class="zoneClass(view.pctWindow)">
        {{ pctText(view.pctWindow) }}
        <span class="zone">{{ zoneText(view.pctWindow) }}</span>
      </div>
      <div v-if="view" class="track" :class="zoneClass(view.pctWindow)">
        <div class="fill" :style="{ width: `${(view.pctWindow ?? 0) * 100}%` }"></div>
        <i v-for="t in [20, 40, 60, 80]" :key="t" class="tick" :style="{ left: `${t}%` }"></i>
      </div>
      <div v-if="view" class="tiny muted-2">
        {{ view.errorW || `样本 ${view.days} 日 · 自 ${view.windowStart}` }}
      </div>
      <div v-else class="tiny muted">—</div>
    </div>

    <div class="card">
      <div class="label">成立以来百分位</div>
      <div v-if="view" class="big num" :class="zoneClass(view.pctAll)">
        {{ pctText(view.pctAll) }}
        <span class="zone">{{ zoneText(view.pctAll) }}</span>
      </div>
      <div v-if="view" class="track" :class="zoneClass(view.pctAll)">
        <div class="fill" :style="{ width: `${(view.pctAll ?? 0) * 100}%` }"></div>
        <i v-for="t in [20, 40, 60, 80]" :key="t" class="tick" :style="{ left: `${t}%` }"></i>
      </div>
      <div v-if="view" class="tiny muted-2">
        {{ view.errorA || (view.allStart ? `样本 ${view.allDays} 日 · 自 ${view.allStart}` : '全历史样本') }}
      </div>
      <div v-else class="tiny muted">—</div>
    </div>
  </section>
</template>

<style scoped>
.cards {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 10px;
}

@media (max-width: 900px) {
  .cards {
    grid-template-columns: 1fr;
  }
}

.card {
  background: var(--bg-panel);
  border: 1px solid var(--line);
  border-radius: 10px;
  padding: 11px 13px 12px;
  display: flex;
  flex-direction: column;
  gap: 5px;
  min-width: 0;
}

.label {
  font-size: 11.5px;
  color: var(--muted-2);
  letter-spacing: 0.02em;
}

.big {
  font-size: 26px;
  line-height: 1.15;
  font-weight: 600;
  display: flex;
  align-items: baseline;
  gap: 8px;
}

.big .zone {
  font-size: 11.5px;
  font-weight: 500;
  padding: 1px 6px;
  border-radius: 3px;
  border: 1px solid currentColor;
  opacity: 0.85;
}

.big.z1,
.big.z2 {
  color: var(--cheap);
}

.big.z3 {
  color: var(--text);
}

.big.z4,
.big.z5 {
  color: var(--rich);
}

.track {
  position: relative;
  height: 4px;
  border-radius: 2px;
  background: linear-gradient(
    90deg,
    rgba(47, 160, 106, 0.5) 0%,
    rgba(47, 160, 106, 0.5) 20%,
    rgba(156, 182, 63, 0.5) 20%,
    rgba(156, 182, 63, 0.5) 40%,
    rgba(125, 143, 150, 0.45) 40%,
    rgba(125, 143, 150, 0.45) 60%,
    rgba(232, 176, 75, 0.5) 60%,
    rgba(232, 176, 75, 0.5) 80%,
    rgba(204, 90, 74, 0.5) 80%
  );
  margin: 2px 0 1px;
}

.track .fill {
  position: absolute;
  inset: 0 auto 0 0;
  border-radius: 2px;
  background: var(--chart-median);
  opacity: 0;
}

.track .tick {
  position: absolute;
  top: -2px;
  width: 1px;
  height: 8px;
  background: rgba(11, 15, 20, 0.75);
}

.warn {
  color: var(--warn);
}

.muted-2 {
  color: var(--muted-2);
}
</style>
