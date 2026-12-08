<script setup lang="ts">
import { computed } from 'vue'
import { fmt, type SnapshotItem, type SnapshotPayload } from '../api'

const props = defineProps<{
  snapshot: SnapshotPayload | null
  labels: Record<string, string>
  windowLabel: string
  loading?: boolean
}>()

function zone(pct: number | undefined): 'cheap' | 'mid' | 'rich' | 'unknown' {
  if (pct === undefined || pct === null || Number.isNaN(pct)) return 'unknown'
  if (pct < 0.3) return 'cheap'
  if (pct > 0.7) return 'rich'
  return 'mid'
}

const zoneText = { cheap: '偏低', mid: '中性', rich: '偏高', unknown: '—' } as const

function items(): SnapshotItem[] {
  return props.snapshot?.indicators ?? []
}

function pctText(item: SnapshotItem): string {
  return item.percentile == null ? '—' : `${(item.percentile * 100).toFixed(1)}%`
}

const windowText = computed(() => props.windowLabel)
</script>

<template>
  <div class="cards">
    <div v-for="item in items()" :key="item.expression" class="card">
      <div class="card-head">
        <span class="name">{{ labels[item.expression] || item.expression }}</span>
        <span class="zone tiny" :class="zone(item.percentile)">
          {{ item.ok ? zoneText[zone(item.percentile)] : '不可用' }}
        </span>
      </div>

      <div v-if="item.ok" class="value-row">
        <span class="value num">{{ fmt(item.value, 3) }}</span>
        <span class="pct num" :class="zone(item.percentile)">{{ pctText(item) }}</span>
      </div>
      <div v-else class="value-row">
        <span class="value num muted">—</span>
      </div>

      <div v-if="item.ok" class="bar">
        <div class="bar-track">
          <div class="band cheap"></div>
          <div class="band mid"></div>
          <div class="band rich"></div>
          <div class="marker" :style="{ left: `${(item.percentile! * 100).toFixed(2)}%` }"></div>
        </div>
        <div class="bar-labels tiny">
          <span>0</span><span>30</span><span>70</span><span>100</span>
        </div>
      </div>

      <div v-if="item.ok" class="card-foot tiny">
        <span>
          近 {{ windowText }}分位
          <span v-if="item.cursor && item.date !== item.cursor" class="asof">（值取自 {{ item.date }}）</span>
        </span>
        <span v-if="item.window_start" class="num">{{ item.window_start }} →</span>
      </div>
      <div v-if="item.ok" class="card-foot tiny">
        <span class="muted">
          区间 <span class="num">{{ fmt(item.min, 3) }}</span> ~ <span class="num">{{ fmt(item.max, 3) }}</span>
        </span>
        <span class="muted">{{ item.window_days }} 日样本</span>
      </div>
      <div v-if="!item.ok && item.error" class="card-foot tiny err">{{ item.error }}</div>
    </div>
    <div v-if="loading" class="card loading tiny muted">计算中…</div>
  </div>
</template>

<style scoped>
.cards {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(215px, 1fr));
  gap: 10px;
}

.card {
  background: var(--bg-panel);
  border: 1px solid var(--line);
  border-radius: 10px;
  padding: 11px 13px 10px;
}

.card.loading {
  display: grid;
  place-items: center;
  min-height: 120px;
}

.card-head {
  display: flex;
  justify-content: space-between;
  align-items: baseline;
  gap: 8px;
}

.name {
  font-size: 12.5px;
  color: var(--muted);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.zone.cheap,
.pct.cheap {
  color: var(--cheap);
}
.zone.rich,
.pct.rich {
  color: var(--rich);
}
.zone.mid,
.pct.mid {
  color: var(--accent);
}
.zone.unknown {
  color: var(--muted-2);
}

.value-row {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  margin: 4px 0 7px;
}

.value {
  font-size: 25px;
  line-height: 1.1;
  letter-spacing: -0.01em;
}

.pct {
  font-size: 15px;
}

.bar {
  margin-bottom: 6px;
}

.bar-track {
  position: relative;
  height: 7px;
  border-radius: 4px;
  overflow: hidden;
  display: flex;
}

.band {
  height: 100%;
}

.band.cheap {
  width: 30%;
  background: rgba(63, 176, 122, 0.3);
}
.band.mid {
  width: 40%;
  background: rgba(224, 164, 88, 0.22);
}
.band.rich {
  width: 30%;
  background: rgba(224, 87, 79, 0.3);
}

.marker {
  position: absolute;
  top: -2px;
  width: 2px;
  height: 11px;
  background: var(--text);
  box-shadow: 0 0 0 1px rgba(11, 15, 20, 0.9);
  transform: translateX(-1px);
}

.bar-labels {
  display: flex;
  justify-content: space-between;
  color: var(--muted-2);
  margin-top: 3px;
}

.card-foot {
  display: flex;
  justify-content: space-between;
  gap: 8px;
  color: var(--muted-2);
  margin-top: 2px;
}

.err {
  color: #ff9d95;
}

.asof {
  color: #6b7a8b;
}
</style>
