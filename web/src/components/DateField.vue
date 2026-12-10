<script setup lang="ts">
/**
 * 日期输入：显示与输入统一成 YYYY-MM-DD。
 *
 * 用原生 <input type="date"> 时，控件里的显示格式由浏览器区域设置决定
 * （中文 Windows 会渲染成 12/07/2026，改不了），所以这里自己画一个文本框，
 * 原生的日历控件退到后面，只用来弹选择器。
 */
import { ref, watch } from 'vue'

const props = defineProps<{
  modelValue: string | null
  min?: string
  max?: string
}>()
const emit = defineEmits<{ (e: 'update:modelValue', v: string | null): void }>()

const text = ref(props.modelValue || '')
const bad = ref(false)
const picker = ref<HTMLInputElement | null>(null)
let badTimer: number | undefined

watch(
  () => props.modelValue,
  (v) => {
    text.value = v || ''
  },
)

function pad(n: number | string): string {
  return String(Number(n)).padStart(2, '0')
}

/** 接受 2026-12-07 / 2026/12/7 / 2026.12.07 / 20261207，输出 YYYY-MM-DD */
function normalize(raw: string): string | null {
  const s = raw.trim().replace(/[./\s]/g, '-').replace(/-+/g, '-')
  if (!s) return null
  const m = s.match(/^(\d{4})-(\d{1,2})-(\d{1,2})$/) || s.match(/^(\d{4})(\d{2})(\d{2})$/)
  if (!m) return null
  const iso = `${m[1]}-${pad(m[2])}-${pad(m[3])}`
  const d = new Date(`${iso}T00:00:00`)
  if (Number.isNaN(d.getTime())) return null
  // 2026-02-31 会被 Date 悄悄纠正成 03-03，这里挡掉
  if (d.getMonth() + 1 !== Number(m[2]) || d.getDate() !== Number(m[3])) return null
  return iso
}

function clip(iso: string): string {
  if (props.min && iso < props.min) return props.min
  if (props.max && iso > props.max) return props.max
  return iso
}

function commit() {
  const iso = normalize(text.value)
  if (iso === null) {
    if (!text.value.trim()) {
      text.value = props.modelValue || ''
      return
    }
    bad.value = true
    window.clearTimeout(badTimer)
    badTimer = window.setTimeout(() => (bad.value = false), 1200)
    text.value = props.modelValue || ''
    return
  }
  const next = clip(iso)
  text.value = next
  if (next !== props.modelValue) emit('update:modelValue', next)
}

function openPicker() {
  const el = picker.value
  if (!el) return
  const anyEl = el as HTMLInputElement & { showPicker?: () => void }
  if (typeof anyEl.showPicker === 'function') {
    try {
      anyEl.showPicker()
      return
    } catch {
      /* 某些浏览器要求可见元素，退到 click */
    }
  }
  el.click()
}

function onPick(e: Event) {
  const v = (e.target as HTMLInputElement).value
  if (v) {
    emit('update:modelValue', clip(v))
    text.value = clip(v)
  }
}
</script>

<template>
  <span class="datefield" :class="{ bad }" :title="bad ? '格式应是 YYYY-MM-DD' : ''">
    <input
      class="text num"
      type="text"
      inputmode="numeric"
      spellcheck="false"
      placeholder="YYYY-MM-DD"
      :value="text"
      @input="(e) => (text = (e.target as HTMLInputElement).value)"
      @keydown.enter.prevent="commit"
      @blur="commit"
    />
    <button class="cal" type="button" title="打开日历" tabindex="-1" @click="openPicker">🗓</button>
    <input
      ref="picker"
      class="native"
      type="date"
      tabindex="-1"
      aria-hidden="true"
      :value="modelValue || ''"
      :min="min"
      :max="max"
      @change="onPick"
    />
  </span>
</template>

<style scoped>
.datefield {
  position: relative;
  display: inline-flex;
  align-items: center;
  border: 1px solid var(--line);
  border-radius: 6px;
  background: var(--bg-raised);
  overflow: hidden;
}

.datefield.bad {
  border-color: var(--rich);
}

.text {
  width: 112px;
  border: none;
  background: transparent;
  padding: 4px 2px 4px 9px;
  outline: none;
  font-size: 13px;
  font-variant-numeric: tabular-nums;
}

.cal {
  border: none;
  border-left: 1px solid var(--line-soft);
  border-radius: 0;
  background: transparent;
  padding: 3px 6px;
  font-size: 12px;
  line-height: 1;
  opacity: 0.7;
}

.cal:hover {
  opacity: 1;
  background: var(--bg-panel);
}

/* 原生控件只用于弹选择器：锚在按钮下面，1px 大小，不参与布局 */
.native {
  position: absolute;
  right: 4px;
  bottom: 0;
  width: 1px;
  height: 1px;
  padding: 0;
  border: none;
  opacity: 0;
  pointer-events: none;
}
</style>
