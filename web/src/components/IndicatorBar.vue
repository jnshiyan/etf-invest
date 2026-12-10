<script setup lang="ts">
import { computed, ref } from 'vue'
import { api, type Catalog, type IndicatorDef } from '../api'

const props = defineProps<{
  catalog: Catalog | null
  custom: IndicatorDef[]
  selected: string[]
  labels: Record<string, string>
  code: string
  window: string
  availability: Record<string, boolean>
}>()

const emit = defineEmits<{
  (e: 'update:selected', value: string[]): void
  (e: 'added', payload: { expression: string; label: string }): void
  (e: 'changed'): void
}>()

const showEditor = ref(false)
const expr = ref('')
const name = ref('')
const persist = ref(true)
const busy = ref(false)
const error = ref('')
const hints = computed(() => Object.entries(props.catalog?.functions || {}))

function isOn(expression: string) {
  return props.selected.includes(expression)
}

function toggle(expression: string) {
  const cur = [...props.selected]
  const i = cur.indexOf(expression)
  if (i >= 0) {
    if (cur.length === 1) return
    cur.splice(i, 1)
  } else {
    if (cur.length >= 3) cur.pop()
    cur.push(expression)
  }
  emit('update:selected', cur)
}

const VAR_NAMES = [
  'close','open','high','low','volume','pe','pb','dividend_yield',
  'dividend_yield_est','roe','bond_yield','cons_count',
]

function missingVars(expression: string): string[] {
  return VAR_NAMES.filter(
    (v) => new RegExp(`\b${v}\b`).test(expression) && props.availability?.[v] === false,
  )
}

function unavailableTitle(expression: string): string {
  const miss = missingVars(expression)
  return miss.length ? `该指数缺少 ${miss.join(' / ')} 数据` : ''
}

async function addCustom() {
  const expression = expr.value.trim()
  if (!expression) return
  busy.value = true
  error.value = ''
  try {
    const res = await api.snapshot(props.code, { expressions: expression, window: props.window })
    const item = res.indicators[0]
    if (!item || item.error) {
      error.value = item?.error || '无法计算该表达式'
      return
    }
    if (item.value === undefined) {
      error.value = '该表达式在当前标的上没有可用数据（可能缺少所需变量）'
      return
    }
    const label = name.value.trim() || expression
    if (persist.value && name.value.trim()) {
      await api.saveIndicator({ name: label, expression })
      emit('changed')
    }
    emit('added', { expression, label })
    expr.value = ''
    name.value = ''
    showEditor.value = false
  } catch (e) {
    error.value = String(e)
  } finally {
    busy.value = false
  }
}

async function removeCustom(id: string) {
  await api.deleteIndicator(id)
  emit('changed')
}
</script>

<template>
  <div class="bar">
    <div class="chips">
      <button
        v-for="b in catalog?.builtin_indicators || []"
        :key="b.id"
        class="chip"
        :class="{ on: isOn(b.expression), off: missingVars(b.expression).length }"
        :title="unavailableTitle(b.expression) || b.description || b.expression"
        @click="toggle(b.expression)"
      >
        {{ b.name }}
      </button>
      <button
        v-for="c in custom"
        :key="c.id"
        class="chip custom"
        :class="{ on: isOn(c.expression), off: missingVars(c.expression).length }"
        :title="unavailableTitle(c.expression) || c.expression + '  (右键删除)'"
        @click="toggle(c.expression)"
        @contextmenu.prevent="removeCustom(c.id)"
      >
        {{ c.name }}
        <span class="x" @click.stop="removeCustom(c.id)">×</span>
      </button>
      <button class="chip add" :class="{ on: showEditor }" @click="showEditor = !showEditor">
        ＋ 自定义表达式
      </button>
    </div>

    <div v-if="showEditor" class="editor">
      <div class="row">
        <input v-model="expr" class="expr" type="text" placeholder="(pe + pb) / 2    或    pe.percentile(10y)" @keyup.enter="addCustom" />
        <input v-model="name" class="nm" type="text" placeholder="名字（可留空）" @keyup.enter="addCustom" />
        <button class="primary" :disabled="busy || !expr.trim()" @click="addCustom">
          {{ busy ? '校验中' : '加到图表' }}
        </button>
      </div>
      <label class="tiny muted persist">
        <input v-model="persist" type="checkbox" />
        填了名字就顺便存成自定义指标（右键 chip 可删）
      </label>
      <div v-if="error" class="tiny err">{{ error }}</div>
      <div v-else class="hints tiny">
        <span
          v-for="[sig, desc] in hints"
          :key="sig"
          class="hint"
          :title="desc"
          @click="expr = expr ? `${expr} ${sig.split('(')[0]}` : sig"
        >{{ sig }}</span>
      </div>
      <div class="tiny muted vars">
        变量：<code v-for="(v, k) in catalog?.variables || {}" :key="k" :title="v" @click="expr = expr + (expr ? ' ' : '') + k">{{ k }}</code>
      </div>
    </div>
  </div>
</template>

<style scoped>
.bar {
  border-top: 1px solid var(--line);
  padding-top: 12px;
}

.chips {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}

.chip {
  font-size: 12.5px;
  padding: 4px 9px;
  border-radius: 999px;
  background: transparent;
  border: 1px solid var(--line);
  color: var(--muted);
}

.chip:hover {
  color: var(--text);
  border-color: var(--accent-line);
}

.chip.on {
  background: var(--accent-dim);
  border-color: var(--accent-line);
  color: var(--accent-strong);
}

.chip.add {
  border-style: dashed;
}

.chip.off {
  opacity: 0.4;
  border-style: dotted;
}

.chip.custom .x {
  margin-left: 4px;
  opacity: 0.4;
  font-size: 11px;
}

.chip.custom:hover .x {
  opacity: 0.8;
}

.editor {
  margin-top: 10px;
  background: var(--bg-panel);
  border: 1px solid var(--line);
  border-radius: 9px;
  padding: 10px 12px;
}

.row {
  display: flex;
  gap: 7px;
}

.expr {
  flex: 3;
  font-family: var(--mono);
  font-size: 13px;
}

.nm {
  flex: 1;
  min-width: 110px;
}

.persist {
  display: flex;
  align-items: center;
  gap: 6px;
  margin-top: 7px;
}

.hints {
  display: flex;
  flex-wrap: wrap;
  gap: 4px 10px;
  margin-top: 7px;
  color: var(--muted-2);
}

.hint {
  font-family: var(--mono);
  cursor: pointer;
  border-bottom: 1px dotted var(--line-strong);
}

.hint:hover {
  color: var(--accent);
}

.vars {
  margin-top: 6px;
  display: flex;
  flex-wrap: wrap;
  gap: 5px;
  align-items: center;
}

.vars code {
  font-family: var(--mono);
  background: var(--bg-raised);
  border: 1px solid var(--line-soft);
  border-radius: 4px;
  padding: 0 5px;
  cursor: pointer;
  color: var(--muted);
}

.vars code:hover {
  color: var(--accent);
  border-color: rgba(232, 177, 105, 0.4);
}

.err {
  color: var(--rich);
  margin-top: 6px;
}
</style>
