<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { get, post, put } from '../../api'
import AgentForm, { type AgentDraft } from '../../components/AgentForm.vue'
import DataTable from '../../components/DataTable.vue'
import Drawer from '../../components/Drawer.vue'
import StatusPill from '../../components/StatusPill.vue'
import { toast } from '../../toast'
import { workflowLabel } from '../../workflow-label'

type Agent = AgentDraft & { id: number; disabled: boolean; model_listed: boolean; workflows: string[] }
const agents = ref<Agent[]>([]), models = ref<Record<string, string[]>>({}), sel = ref<AgentDraft | null>(null), busy = ref<string | null>(null)
const current = computed(() => agents.value.find(a => a.id === sel.value?.id))
const rows = computed(() => agents.value.map(agent => ({
  ...agent,
  used: agent.workflows.map(workflowLabel).join(', ') || 'None',
})))

async function load() {
  try { [agents.value, models.value] = await Promise.all([get<Agent[]>('api/agents'), get<Record<string, string[]>>('api/agents/models')]) }
  catch (e) { toast(e) }
}
function create() { sel.value = { id: null, name: '', provider: Object.keys(models.value)[0] ?? '', model: '', instructions: '', max_tokens: null } }
function open(agent: Agent) {
  const { id, name, provider, model, instructions, max_tokens } = agent
  sel.value = { id, name, provider, model, instructions, max_tokens }
}
async function save() {
  const d = sel.value!
  busy.value = 'save'
  const body = { name: d.name, provider: d.provider, model: d.model, instructions: d.instructions, max_tokens: typeof d.max_tokens === 'number' ? d.max_tokens : null }
  try { d.id ? await put(`api/agents/${d.id}`, body) : await post('api/agents', body); toast('Agent saved'); sel.value = null; await load() }
  catch (e) { toast(e) }
  finally { busy.value = null }
}
async function toggle() {
  const a = current.value!
  busy.value = 'state'
  try { await post(`api/agents/${a.id}/state`, { disabled: !a.disabled }); toast(a.disabled ? 'Agent enabled' : 'Agent disabled'); sel.value = null; await load() }
  catch (e) { toast(e) }
  finally { busy.value = null }
}
onMounted(load)
</script>
<template>
  <section class="page">
    <div class="page-toolbar"><div class="toolbar-end"><button class="btn primary" @click="create">New agent</button></div></div>
    <DataTable clickable :rows="rows" empty-text="No agents yet." :columns="[{key:'name',label:'Agent'},{key:'provider',label:'Provider'},{key:'model',label:'Model',mono:true},{key:'used',label:'Workflows'},{key:'state',label:'State'}]" @select="open">
      <template #model="{ row }">{{ row.model }} <StatusPill v-if="!row.model_listed" status="warn" label="Model missing" /></template>
      <template #state="{ row }"><StatusPill :status="row.disabled ? 'off' : 'ok'" :label="row.disabled ? 'Disabled' : 'Enabled'" /></template>
    </DataTable>
    <Drawer :open="!!sel" :title="sel?.id ? sel.name : 'New agent'" @close="sel = null">
      <template v-if="sel">
        <div class="callout info"><span>The agent reads the input and result of a finished workflow and writes findings. Use the <router-link to="/admin/workflows">Workflows</router-link> page to assign it.</span></div>
        <AgentForm :model-value="sel" :models="models" />
      </template>
      <template #footer><button v-if="current" class="btn" :disabled="!!busy" @click="toggle">{{ current.disabled ? 'Enable' : 'Disable' }}</button><span class="sp" />
        <button class="btn" @click="sel = null">Cancel</button><button class="btn primary" :disabled="!sel?.name.trim() || !sel?.model || !!busy" @click="save"><span v-if="busy==='save'" class="spinner" />Save agent</button></template>
    </Drawer>
  </section>
</template>
