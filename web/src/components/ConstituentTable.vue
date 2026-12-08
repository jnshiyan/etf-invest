<script setup lang="ts">
import { ref } from 'vue'
import { api, fmt, type ConstituentPayload } from '../api'

const props = defineProps<{ payload: ConstituentPayload | null; code: string }>()
const expanded = ref(false)
const full = ref<ConstituentPayload | null>(null)
const busy = ref(false)

async function toggle() {
  expanded.value = !expanded.value
  if (expanded.value && !full.value) {
    busy.value = true
    try {
      full.value = await api.constituents(props.code, 0)
    } catch {
      full.value = props.payload
    } finally {
      busy.value = false
    }
  }
}

function items() {
  const src = expanded.value ? full.value : props.payload
  return src?.items ?? []
}
</script>

<template>
  <div class="box">
    <div class="head">
      <div>
        <span class="label">成分股</span>
        <span v-if="payload?.as_of" class="tiny muted"> 截至 {{ payload.as_of }} · 共 {{ payload.count }} 只</span>
      </div>
      <button class="ghost tiny" @click="toggle">
        {{ expanded ? '只看前 10' : '展开全部' }}
      </button>
    </div>
    <div v-if="!payload?.items?.length" class="tiny muted pad">这个指数没有成分股数据</div>
    <table v-else>
      <thead>
        <tr>
          <th class="idx">#</th>
          <th>代码</th>
          <th>名称</th>
          <th class="num-col">权重</th>
          <th class="bar-col"></th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="(it, i) in items()" :key="it.stock_code">
          <td class="idx num">{{ i + 1 }}</td>
          <td class="num">{{ it.stock_code }}</td>
          <td>{{ it.stock_name }}</td>
          <td class="num-col num">{{ fmt(it.weight, 2) }}%</td>
          <td class="bar-col">
            <div class="wbar" :style="{ width: `${Math.min(100, (it.weight / (items()[0]?.weight || 1)) * 100)}%` }"></div>
          </td>
        </tr>
      </tbody>
    </table>
  </div>
</template>

<style scoped>
.box {
  background: var(--bg-panel);
  border: 1px solid var(--line);
  border-radius: 10px;
  padding: 12px 14px;
}

.head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: 8px;
}

.pad {
  padding: 8px 0;
}

table {
  width: 100%;
  border-collapse: collapse;
  font-size: 13px;
}

th {
  text-align: left;
  font-weight: 500;
  color: var(--muted-2);
  font-size: 11.5px;
  border-bottom: 1px solid var(--line);
  padding: 4px 6px;
}

td {
  padding: 4px 6px;
  border-bottom: 1px solid var(--line-soft);
}

tr:last-child td {
  border-bottom: none;
}

.idx {
  width: 30px;
  color: var(--muted-2);
}

.num-col {
  text-align: right;
  width: 76px;
}

.bar-col {
  width: 110px;
}

.wbar {
  height: 5px;
  border-radius: 3px;
  background: linear-gradient(90deg, rgba(224, 164, 88, 0.55), rgba(224, 164, 88, 0.18));
}
</style>
