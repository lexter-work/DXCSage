<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { get } from '../api'
import DataTable from '../components/DataTable.vue'

const rows = ref<any[]>([])
onMounted(async () => (rows.value = (await get<any[]>('api/usage/me')).map(r => ({ ...r, id: r.day }))))
const columns = [
  { key: 'day', label: 'Day', mono: true }, { key: 'requests', label: 'Requests', num: true },
  { key: 'tokens_in', label: 'Tokens in', num: true }, { key: 'tokens_out', label: 'Tokens out', num: true },
  { key: 'workflow_calls', label: 'Workflow calls', num: true }, { key: 'task_calls', label: 'Task calls', num: true },
]
</script>
<template>
  <section class="page">
    <DataTable :columns="columns" :rows="rows">
      <template v-for="c in columns.filter(c => c.num)" :key="c.key" #[c.key]="{ row }">{{ row[c.key].toLocaleString() }}</template>
    </DataTable>
  </section>
</template>
