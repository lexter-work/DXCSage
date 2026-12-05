<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { get, post } from '../../api'
import DataTable from '../../components/DataTable.vue'
import Icon from '../../components/Icon.vue'
import { toast } from '../../toast'

// The event names sage_api writes (offered as suggestions in the filter).
const EVENTS = ['auth.bootstrap', 'auth.fail', 'auth.login', 'auth.password_change', 'chat.create', 'chat.delete', 'chat.name', 'config.change', 'run.cancel', 'run.end',
  'run.start', 'system.create', 'system.credentials', 'system.disable', 'system.health_check', 'system.update', 'tool.call', 'tool.end', 'tool.step',
  'queue.add', 'queue.remove', 'queue.run_now', 'sap.lookup', 'workflow.disable', 'workflow.enable', 'workflow.setup']
const rows = ref<any[]>([]), event = ref(''), actor = ref(''), verified = ref<string | null>(null), busy = ref<string | null>(null)
const latest = computed(() => rows.value[0]?.id ?? 0)
async function load() {
  if (busy.value) return
  busy.value = 'load'
  try {
    const q = new URLSearchParams(); if (event.value) q.set('event', event.value); if (actor.value) q.set('actor', actor.value)
    rows.value = await get(`api/audit?${q}`)
  } finally { busy.value = null }
}
async function verify() {
  if (busy.value) return
  busy.value = 'verify'
  try {
    const r = await post('api/audit/verify')
    verified.value = r.ok ? `Audit chain verified. No tampering found in ${latest.value.toLocaleString()} entries.` : `The chain is broken at entry ${r.bad_id}.`
    if (!r.ok) toast(verified.value)
  } finally { busy.value = null }
}
const fam = (e: string) => e.split('.')[0] + '.'
const act = (e: string) => e.split('.').slice(1).join('.')
const when = (ts: string) => new Date(ts).toLocaleString([], { day: '2-digit', month: 'short', hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false })
onMounted(load)
</script>
<template>
  <section class="page">
    <div class="page-toolbar">
      <form class="toolbar-controls" aria-label="Filter audit entries" @submit.prevent="load">
        <input v-model="event" class="field mono" list="evlist" placeholder="Event, e.g. tool.step" aria-label="Event">
        <datalist id="evlist"><option v-for="e in EVENTS" :key="e" :value="e" /></datalist>
        <input v-model="actor" class="field audit-actor" placeholder="Actor" aria-label="Actor">
        <button class="btn" type="submit" :disabled="busy !== null"><span v-if="busy==='load'" class="spinner" />Filter</button>
      </form>
      <div class="toolbar-end">
        <span class="toolbar-meta">Showing the latest {{ rows.length }} of {{ latest.toLocaleString() }}</span>
        <button class="btn" type="button" :disabled="busy !== null" @click="verify"><span v-if="busy==='verify'" class="spinner" />Verify chain</button>
        <a class="btn" href="api/audit/export.csv" download>Export CSV</a>
      </div>
    </div>
    <div v-if="verified && verified.startsWith('Audit chain verified')" class="ok-line"><Icon name="check" />{{ verified }}</div>
    <DataTable :rows="rows" :columns="[{key:'id',label:'#',num:true},{key:'ts',label:'Time',mono:true},{key:'event',label:'Event'},{key:'actor',label:'Actor'},{key:'run_id',label:'Run',num:true},{key:'detail',label:'Detail'}]">
      <template #id="{ row }">{{ row.id.toLocaleString() }}</template>
      <template #ts="{ row }">{{ when(row.ts) }}</template>
      <template #event="{ row }"><span class="ev" :class="{ warn: row.event === 'auth.fail' }"><span>{{ fam(row.event) }}</span><b>{{ act(row.event) }}</b></span></template>
      <template #run_id="{ row }">{{ row.run_id ?? '—' }}</template>
      <template #detail="{ row }"><span class="wrapcell">{{ row.detail.length > 160 ? row.detail.slice(0, 160) + '…' : row.detail }}</span></template>
    </DataTable>
  </section>
</template>

<style scoped>
.toolbar-controls { flex:1 1 330px }
.toolbar-controls .field { flex:1 1 115px; max-width:min(220px,100%) }
.toolbar-controls .audit-actor { max-width:min(160px,100%) }
</style>
