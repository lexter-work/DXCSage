<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { get, post, put } from '../api'
import { toast } from '../toast'
import { workflowLabel } from '../workflow-label'
import AgentForm, { type AgentDraft } from './AgentForm.vue'
import Drawer from './Drawer.vue'

const props = defineProps<{ workflow: string }>()
type Info = { agent_id: number | null; on_runs: boolean; on_schedules: boolean; advice: string; tier: string; schedulable: boolean }
type Agent = { id: number; name: string; model: string; disabled: boolean; model_listed: boolean }
const info = ref<Info | null>(null), agents = ref<Agent[]>([]), models = ref<Record<string, string[]>>({})
const draft = ref<AgentDraft | null>(null), busy = ref(false), loadFailed = ref(false)
const url = (name: string) => `api/workflows/${encodeURIComponent(name)}/agent`

async function load(name: string) {
  loadFailed.value = false
  try {
    const [i, a, m] = await Promise.all([get<Info>(url(name)), get<Agent[]>('api/agents'), get<Record<string, string[]>>('api/agents/models')])
    if (name !== props.workflow) return
    info.value = i; agents.value = a; models.value = m
  } catch (e) { loadFailed.value = true; toast(e) }
}
onMounted(() => load(props.workflow))

const chosen = computed(() => agents.value.find(agent => agent.id === info.value?.agent_id))
async function save() {
  const i = info.value!
  busy.value = true
  try { info.value = await put<Info>(url(props.workflow), { agent_id: i.agent_id, on_runs: i.on_runs, on_schedules: i.on_schedules }); toast('Agent saved for this workflow') }
  catch (e) { toast(e) }
  finally { busy.value = false }
}
function create() { draft.value = { id: null, name: `${workflowLabel(props.workflow)} agent`.slice(0, 60), provider: Object.keys(models.value)[0] ?? '', model: '', instructions: '', max_tokens: null } }
async function saveNew() {
  const d = draft.value!
  busy.value = true
  try {
    const made = await post<Agent>('api/agents', { name: d.name, provider: d.provider, model: d.model, instructions: d.instructions, max_tokens: typeof d.max_tokens === 'number' ? d.max_tokens : null })
    agents.value = [...agents.value, made]; info.value!.agent_id = made.id; draft.value = null
    toast('Agent created. Save to assign it.')
  } catch (e) { toast(e) }
  finally { busy.value = false }
}
</script>
<template>
  <section class="agent-panel" aria-label="Analysis agent">
    <h3>Agent</h3>
    <div v-if="loadFailed" class="rowx" role="status">
      <span>Could not load the agent assignment.</span>
      <button class="btn" @click="load(workflow)">Retry</button>
    </div>
    <p v-else-if="!info" class="muted" role="status">Loading agent assignment…</p>
    <template v-else>
      <p class="help"><b>{{ info.tier }}</b> model suggested. {{ info.advice }}</p>
      <div class="rowx">
        <select v-model="info.agent_id" class="field" aria-label="Agent of this workflow" :disabled="busy">
          <option :value="null">No agent</option>
          <option v-for="a in agents" :key="a.id" :value="a.id">{{ a.name }} ({{ a.model }}){{ a.disabled ? ' · disabled' : '' }}</option>
        </select>
        <button type="button" class="btn" @click="create">New agent</button>
      </div>
      <p v-if="chosen?.disabled" class="help bad" role="alert">This agent is disabled.</p>
      <p v-else-if="chosen && !chosen.model_listed" class="help bad" role="alert">The model of this agent is no longer in the model list.</p>
      <template v-if="info.agent_id">
        <label class="chk"><input v-model="info.on_runs" type="checkbox"> Analyze chat and slash command runs</label>
        <label v-if="info.schedulable" class="chk"><input v-model="info.on_schedules" type="checkbox"> Analyze scheduled runs when the result changes</label>
        <p v-if="!info.on_runs && !(info.schedulable && info.on_schedules)" class="help bad" role="status">No switch is on. No analysis runs.</p>
        <p class="help">Analysis sends workflow input and results to the model provider and uses tokens.</p>
      </template>
      <div><button type="button" class="btn primary" :disabled="busy" @click="save">Save agent choice</button></div>
    </template>
    <Drawer :open="!!draft" title="New agent" @close="draft = null">
      <AgentForm v-if="draft" :model-value="draft" :models="models" />
      <template #footer><button class="btn" @click="draft = null">Cancel</button><button class="btn primary" :disabled="!draft?.name.trim() || !draft?.model || busy" @click="saveNew">Create agent</button></template>
    </Drawer>
  </section>
</template>
<style scoped>
.agent-panel { display:grid; gap:8px; margin-top:22px; padding-top:16px; border-top:1px solid var(--line) }
h3,p { margin:0 }
select { max-width:100%; flex:1 1 240px }
h3 { font-size:15px }
</style>
