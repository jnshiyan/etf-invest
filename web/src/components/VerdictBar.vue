<script setup lang="ts">
/**
 * 首屏三结论：量能 / 估值 / 盈利。
 *
 * 坏话先说在前面：徽标是「读数」不是「建议」。每个徽标都绑定一段 caliber（口径），
 * 点开就能看到它到底怎么算的——没有资金流数据就不叫「资金火热」，
 * 没有一致预期就不叫「增速」。
 */
import { computed, ref } from 'vue'
import type { Verdict } from '../api'

const props = defineProps<{
  verdicts?: Record<string, Verdict>
  staleDays?: number | null
  valuationLastDate?: string | null
}>()

const ORDER: { key: string; name: string }[] = [
  { key: 'volume', name: '量能' },
  { key: 'valuation', name: '估值' },
  { key: 'roe', name: '盈利' },
]

const openKey = ref<string | null>(null)

const items = computed(() =>
  ORDER.map((o) => {
    const v = props.verdicts?.[o.key]
    return {
      key: o.key,
      name: o.name,
      label: v?.label || '暂无结论',
      detail: v?.detail || '数据不足',
      caliber: v?.caliber || '',
      level: v?.level || 'unknown',
    }
  }),
)

const openItem = computed(() => items.value.find((i) => i.key === openKey.value) || null)

const staleText = computed(() => {
  const d = props.staleDays
  if (d === null || d === undefined) return ''
  if (d <= 2) return `估值锚点 ${props.valuationLastDate}`
  return `估值锚点 ${props.valuationLastDate}（已 ${d} 天未更新，之后按点位外推）`
})

const staleLevel = computed(() => {
  const d = props.staleDays
  if (d === null || d === undefined) return 'unknown'
  if (d > 30) return 'rich'
  if (d > 7) return 'fair'
  return 'ok'
})

function toggle(key: string) {
  openKey.value = openKey.value === key ? null : key
}
</script>

<template>
  <section class="verdict-bar">
    <div class="badges">
      <button
        v-for="it in items"
        :key="it.key"
        class="badge"
        :class="[it.level, { open: openKey === it.key }]"
        :title="it.detail"
        @click="toggle(it.key)"
      >
        <span class="kind">{{ it.name }}</span>
        <span class="label">{{ it.label }}</span>
      </button>
      <span class="spacer"></span>
      <span v-if="staleText" class="stale" :class="staleLevel">{{ staleText }}</span>
    </div>
    <div v-if="openItem" class="caliber tiny">
      <b>{{ openItem.name }}</b>
      <span class="muted">· {{ openItem.detail }}</span>
      <div class="muted-2">{{ openItem.caliber }}</div>
    </div>
  </section>
</template>

<style scoped>
.verdict-bar {
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.badges {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}

.badge {
  display: inline-flex;
  align-items: baseline;
  gap: 7px;
  padding: 5px 11px;
  border-radius: 999px;
  border: 1px solid var(--line);
  background: var(--bg-panel);
  font-size: 13px;
  transition: border-color 0.12s, background 0.12s;
}

.badge:hover {
  border-color: var(--line-strong);
}

.badge .kind {
  color: var(--muted-2);
  font-size: 11.5px;
}

.badge .label {
  font-weight: 600;
}

.badge.cheap .label {
  color: var(--cheap);
}

.badge.fair .label {
  color: var(--accent);
}

.badge.rich .label {
  color: var(--rich);
}

.badge.unknown .label {
  color: var(--muted-2);
}

.badge.open {
  background: var(--bg-raised);
  border-color: var(--accent-line);
}

.spacer {
  flex: 1;
}

.stale {
  font-size: 11.5px;
  color: var(--muted-2);
}

.stale.fair {
  color: var(--warn);
}

.stale.rich {
  color: var(--rich);
}

.caliber {
  background: var(--bg-panel);
  border: 1px solid var(--line-soft);
  border-radius: 8px;
  padding: 7px 10px;
  line-height: 1.6;
}

.caliber .muted-2 {
  margin-top: 2px;
}
</style>
