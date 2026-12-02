<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { get } from '../../api'
import DataTable from '../../components/DataTable.vue'

const all = ref<any[]>([]), user = ref('')
onMounted(async () => (all.value = (await get<any[]>('api/usage')).map(r => ({ ...r, id: `${r.user_id}-${r.day}` }))))
const users = computed(() => [...new Set(all.value.map(r => r.username))])
const rows = computed(() => user.value ? all.value.filter(r => r.username === user.value) : all.value)
const sum = (k: string) => rows.value.reduce((n, r) => n + r[k], 0)
const cols = [
  { key: 'username', label: 'User' }, { key: 'day', label: 'Day', mono: true }, { key: 'requests', label: 'Requests', num: true },
  { key: 'tokens_in', label: 'Tokens in', num: true }, { key: 'tokens_out', label: 'Tokens out', num: true },
  { key: 'workflow_calls', label: 'Workflow calls', num: true }, { key: 'task_calls', label: 'Task calls', num: true },
]
</script>
<template>
  <section class="page">
    <div class="page-toolbar">
      <div class="toolbar-controls">
        <select v-model="user" class="field" aria-label="User"><option value="">All users</option><option v-for="u in users" :key="u">{{ u }}</option></select>
      </div>
    </div>
    <DataTable :rows="rows" :columns="cols">
      <template v-for="c in cols.filter(c => c.num)" :key="c.key" #[c.key]="{ row }">{{ row[c.key].toLocaleString() }}</template>
      <template v-if="rows.length" #foot>
        <tfoot><tr><td>Total</td><td /><td class="num">{{ sum('requests').toLocaleString() }}</td><td class="num">{{ sum('tokens_in').toLocaleString() }}</td>
          <td class="num">{{ sum('tokens_out').toLocaleString() }}</td><td class="num">{{ sum('workflow_calls').toLocaleString() }}</td><td class="num">{{ sum('task_calls').toLocaleString() }}</td></tr></tfoot>
      </template>
    </DataTable>
  </section>
</template>
