<script setup lang="ts">
/**
 * 四个口径的切换（PE / PB / PS / DIV）。
 *
 * 没数据的口径直接禁用并把原因写在 tooltip 里——参考图有 PS 是它自有数据面，
 * 我们没有市销率源，就不摆一个点了没反应的 tab，更不拿 PE×PB 去编一个。
 */
import { computed } from 'vue'
import type { MetricKey, SeriesMeta } from '../api'

const props = defineProps<{
  modelValue: MetricKey
  meta?: SeriesMeta | null
}>()
const emit = defineEmits<{ (e: 'update:modelValue', v: MetricKey): void }>()

const TABS: { key: MetricKey; label: string; short: string; why: string }[] = [
  { key: 'pe', label: '市盈率', short: 'PE', why: '需要 PE 序列' },
  { key: 'pb', label: '市净率', short: 'PB', why: '蛋卷未覆盖该指数，无 PB 源' },
  { key: 'ps', label: '市销率', short: 'PS', why: '当前没有任何可用数据源，禁用而非估算' },
  { key: 'dividend', label: '股息率', short: 'DIV', why: '缺少股息率快照' },
]

const state = computed(() => {
  const m = props.meta
  return TABS.map((t) => {
    let ok = true
    if (m) {
      if (t.key === 'pe') ok = !!m.has_pe
      else if (t.key === 'pb') ok = !!m.has_pb
      else if (t.key === 'ps') ok = !!m.has_ps
      else ok = !!(m.has_dividend_yield_est ?? m.has_dividend_yield)
    }
    return { ...t, ok }
  })
})
</script>

<template>
  <div class="tabs" role="tablist">
    <button
      v-for="t in state"
      :key="t.key"
      role="tab"
      class="tab"
      :class="{ on: modelValue === t.key, off: !t.ok }"
      :disabled="!t.ok"
      :title="t.ok ? `${t.label}（${t.short}）` : `${t.label}不可用：${t.why}`"
      :aria-selected="modelValue === t.key"
      @click="emit('update:modelValue', t.key)"
    >
      {{ t.label }}<span class="short">({{ t.short }})</span>
      <span v-if="!t.ok" class="nope">无数据</span>
    </button>
  </div>
</template>

<style scoped>
.tabs {
  display: flex;
  gap: 2px;
  border-bottom: 1px solid var(--line);
}

.tab {
  border: none;
  border-bottom: 2px solid transparent;
  border-radius: 0;
  background: transparent;
  padding: 7px 12px 8px;
  color: var(--muted);
  font-size: 13.5px;
}

.tab:hover:not(:disabled) {
  background: transparent;
  color: var(--text);
}

.tab.on {
  color: var(--accent);
  border-bottom-color: var(--accent);
}

.tab.off {
  color: var(--muted-2);
  cursor: not-allowed;
}

.tab .short {
  color: inherit;
  opacity: 0.7;
  margin-left: 1px;
}

.nope {
  margin-left: 6px;
  font-size: 10.5px;
  border: 1px solid var(--line);
  border-radius: 3px;
  padding: 0 3px;
  color: var(--muted-2);
}
</style>
