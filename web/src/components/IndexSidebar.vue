<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { api, fmt, type Catalog, type IndexItem } from '../api'

const props = defineProps<{
  items: IndexItem[]
  selected: string | null
  catalog: Catalog | null
  theme?: 'dark' | 'light'
}>()

const emit = defineEmits<{
  (e: 'select', code: string): void
  (e: 'refresh'): void
  (e: 'added', code: string): void
  (e: 'toggle-theme'): void
}>()

const query = ref('')
const category = ref('all')
const newCode = ref('')
const adding = ref(false)
const addError = ref('')
const favs = ref<string[]>(JSON.parse(localStorage.getItem('etfinvest:favs') || '[]'))

const categories = computed(() => {
  const set = new Set(props.items.map((i) => i.category || '其他'))
  return ['all', ...Array.from(set)]
})

const filtered = computed(() => {
  const q = query.value.trim().toLowerCase()
  return props.items
    .filter((i) => (category.value === 'all' ? true : (i.category || '其他') === category.value))
    .filter((i) => !q || i.code.toLowerCase().includes(q) || (i.name || '').toLowerCase().includes(q))
    .sort((a, b) => {
      const fa = favs.value.includes(a.code) ? 0 : 1
      const fb = favs.value.includes(b.code) ? 0 : 1
      if (fa !== fb) return fa - fb
      return (a.name || '').localeCompare(b.name || '', 'zh-Hans-CN')
    })
})

function toggleFav(code: string) {
  const set = new Set(favs.value)
  set.has(code) ? set.delete(code) : set.add(code)
  favs.value = Array.from(set)
  localStorage.setItem('etfinvest:favs', JSON.stringify(favs.value))
}

async function add() {
  const code = newCode.value.trim()
  if (!code) return
  adding.value = true
  addError.value = ''
  try {
    await api.addIndex(code)
    newCode.value = ''
    emit('refresh')
    emit('added', code.toUpperCase())
  } catch (e) {
    addError.value = String(e)
  } finally {
    adding.value = false
  }
}

watch(
  () => props.items.length,
  () => {
    if (filtered.value.length === 0 && props.items.length > 0) {
      category.value = 'all'
    }
  },
)
</script>

<template>
  <aside class="sidebar">
    <div class="brand">
      <div class="mark">◎</div>
      <div class="brand-text">
        <div class="title">指数估值工作台</div>
        <div class="tiny muted">自由表达式 · 任意时点分位</div>
      </div>
      <button
        class="theme-toggle"
        :title="theme === 'light' ? '切到暗色' : '切到亮色'"
        :aria-label="theme === 'light' ? '切到暗色' : '切到亮色'"
        @click="emit('toggle-theme')"
      >
        {{ theme === 'light' ? '◑' : '◐' }}
      </button>
    </div>

    <div class="search">
      <input v-model="query" type="search" placeholder="搜名称或代码" />
    </div>

    <div class="cats">
      <button
        v-for="c in categories"
        :key="c"
        class="chip"
        :class="{ on: category === c }"
        @click="category = c"
      >
        {{ c === 'all' ? '全部' : c }}
      </button>
    </div>

    <div class="list">
      <button
        v-for="item in filtered"
        :key="item.code"
        class="row"
        :class="{ active: item.code === selected }"
        @click="emit('select', item.code)"
      >
        <div class="row-main">
          <div class="row-name">
            <span class="star" :class="{ on: favs.includes(item.code) }" @click.stop="toggleFav(item.code)">★</span>
            {{ item.name }}
          </div>
          <div class="row-meta tiny">
            {{ item.code }}
            <span v-if="item.last_date" class="dot">·</span>
            <span v-if="item.last_date">{{ item.last_date }}</span>
          </div>
        </div>
        <div class="row-num num">
          {{ fmt(item.last_pe) }}
          <div class="row-sub tiny">PE · 收盘 {{ fmt(item.last_close) }}</div>
        </div>
      </button>
      <div v-if="!filtered.length" class="empty tiny muted">没有匹配的指数</div>
    </div>

    <div class="add">
      <div class="label">添加指数</div>
      <div class="add-row">
        <input v-model="newCode" type="text" placeholder="如 931151" @keyup.enter="add" />
        <button class="primary" :disabled="adding || !newCode.trim()" @click="add">
          {{ adding ? '同步中' : '加入' }}
        </button>
      </div>
      <div v-if="addError" class="tiny err">{{ addError }}</div>
      <div v-else class="tiny muted">代码会被官方接口校验，拉不到就报错，不会编数据</div>
    </div>
  </aside>
</template>

<style scoped>
.sidebar {
  border-right: 1px solid var(--line);
  background: var(--bg-panel);
  display: flex;
  flex-direction: column;
  min-height: 0;
}

.brand {
  display: flex;
  gap: 9px;
  align-items: center;
  padding: 14px 12px 10px 14px;
}
.brand-text {
  min-width: 0;
  flex: 1 1 auto;
}

.mark {
  width: 30px;
  height: 30px;
  display: grid;
  place-items: center;
  border-radius: 8px;
  background: var(--accent-dim);
  color: var(--accent);
  font-size: 17px;
}

.title {
  font-size: var(--fs-title);
  font-weight: 600;
  letter-spacing: 0;
  line-height: 1.25;
}

.search {
  padding: 6px 16px 8px;
}

.search input {
  width: 100%;
}

.cats {
  display: flex;
  flex-wrap: wrap;
  gap: 5px;
  padding: 0 16px 10px;
}

.chip {
  padding: 2px 8px;
  font-size: 12px;
  border-radius: 999px;
  background: transparent;
  border: 1px solid var(--line);
  color: var(--muted);
}

.chip.on {
  border-color: var(--accent-line);
  color: var(--accent);
  background: var(--accent-dim);
}

.list {
  flex: 1;
  overflow-y: auto;
  padding: 0 8px 8px;
}

.row {
  width: 100%;
  display: flex;
  justify-content: space-between;
  gap: 8px;
  align-items: center;
  text-align: left;
  background: transparent;
  border: 1px solid transparent;
  border-radius: 8px;
  padding: 7px 9px;
  margin-bottom: 2px;
}

.row:hover {
  background: var(--bg-raised);
  border-color: var(--line-soft);
}

.row.active {
  background: var(--accent-dim);
  border-color: rgba(232, 177, 105, 0.35);
}

.row-name {
  font-size: 13.5px;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
  max-width: 150px;
}

.row.active .row-name {
  color: var(--accent-strong);
}

.row-meta {
  color: var(--muted-2);
  margin-top: 2px;
}

.dot {
  color: var(--muted-2);
}

.row-num {
  text-align: right;
  font-size: 13.5px;
  color: var(--text);
  font-variant-numeric: tabular-nums;
}
.row-sub {
  color: var(--text-3);
  margin-top: 1px;
}

.star {
  color: transparent;
  margin-right: 2px;
  font-size: 11px;
  cursor: pointer;
}

.star:hover {
  color: var(--muted);
}

.star.on {
  color: var(--accent);
}

.empty {
  padding: 14px;
  text-align: center;
}

.add {
  border-top: 1px solid var(--line);
  padding: 12px 16px 16px;
}

.add-row {
  display: flex;
  gap: 6px;
  margin: 6px 0 5px;
}

.add-row input {
  flex: 1;
  min-width: 0;
}

.err {
  color: var(--rich);
  line-height: 1.4;
}

@media (max-width: 900px) {
  .sidebar {
    max-height: 38vh;
    border-right: none;
    border-bottom: 1px solid var(--line);
  }
}
</style>
