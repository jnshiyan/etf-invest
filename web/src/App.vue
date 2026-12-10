<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref } from 'vue'
import { api, type Catalog, type IndexItem } from './api'
import IndexSidebar from './components/IndexSidebar.vue'
import DetailPanel from './components/DetailPanel.vue'

const items = ref<IndexItem[]>([])
const catalog = ref<Catalog | null>(null)
const selected = ref<string | null>(null)
const error = ref('')
const booting = ref(true)
const theme = ref<'dark' | 'light'>('dark')

/** 主题：存 localStorage，切的时候派事件——canvas 里的图表要自己重画。 */
function applyTheme(next: 'dark' | 'light') {
  theme.value = next
  document.documentElement.dataset.theme = next
  localStorage.setItem('etfinvest:theme', next)
  window.dispatchEvent(new Event('etfinvest:theme'))
}

function toggleTheme() {
  applyTheme(theme.value === 'dark' ? 'light' : 'dark')
}

function bootTheme() {
  const saved = localStorage.getItem('etfinvest:theme')
  const prefersLight = window.matchMedia?.('(prefers-color-scheme: light)').matches
  applyTheme(saved === 'light' || (!saved && !!prefersLight) ? 'light' : 'dark')
}

async function loadIndices() {
  try {
    items.value = (await api.indices()).items
  } catch (e) {
    error.value = String(e)
  }
}

async function boot() {
  booting.value = true
  try {
    const [c, list] = await Promise.all([api.catalog(), api.indices()])
    catalog.value = c
    items.value = list.items
    const saved = localStorage.getItem('etfinvest:last')
    selected.value =
      saved && list.items.some((i) => i.code === saved) ? saved : (list.items[0]?.code ?? null)
  } catch (e) {
    error.value = String(e)
  } finally {
    booting.value = false
  }
}

onMounted(() => {
  bootTheme()
  boot()
})

function select(code: string) {
  selected.value = code
  localStorage.setItem('etfinvest:last', code)
}

function onAdded(code: string) {
  loadIndices().then(() => select(code))
}

onBeforeUnmount(() => {
  /* nothing to clean up */
})
</script>

<template>
  <div class="shell">
    <IndexSidebar
      :items="items"
      :selected="selected"
      :catalog="catalog"
      @select="select"
      @refresh="loadIndices"
      @added="onAdded"
      :theme="theme"
      @toggle-theme="toggleTheme"
    />
    <main class="main">
      <div v-if="error" class="banner">{{ error }}</div>
      <div v-if="booting" class="placeholder">正在读取本地数据库…</div>
      <div v-else-if="!items.length" class="placeholder">
        <h2>库还是空的</h2>
        <p class="muted">
          在终端执行 <code>python -m etfinvest seed</code> 同步内置指数清单，或在左侧输入代码手动添加。
        </p>
      </div>
      <DetailPanel v-else-if="selected" :key="selected" :code="selected" :catalog="catalog" @synced="loadIndices" />
      <div v-else class="placeholder">左侧选一个指数开始。</div>
    </main>
  </div>
</template>

<style scoped>
.shell {
  display: grid;
  grid-template-columns: 286px minmax(0, 1fr);
  height: 100%;
  min-height: 0;
}

/* 窄屏：侧栏收到上面，主区占满。原来窄屏下主区被挤成 420-286=134px，
   图上什么都看不清——这本身就是「看不清」的一部分。 */
@media (max-width: 900px) {
  .shell {
    grid-template-columns: minmax(0, 1fr);
    grid-template-rows: auto minmax(0, 1fr);
    height: auto;
  }

  .main {
    padding: 14px 14px 32px;
  }
}

.main {
  min-width: 0;
  overflow-y: auto;
  padding: 22px 26px 40px;
}

.banner {
  background: var(--rich-dim);
  border: 1px solid rgba(242, 119, 92, 0.35);
  color: var(--rich);
  padding: 10px 12px;
  border-radius: 8px;
  margin-bottom: 16px;
}

.placeholder {
  color: var(--muted);
  padding: 60px 0;
  text-align: center;
}

.placeholder h2 {
  color: var(--text);
  font-weight: 600;
}

code {
  font-family: var(--mono);
  background: var(--bg-raised);
  padding: 1px 5px;
  border-radius: 4px;
  font-size: 12px;
}
</style>
