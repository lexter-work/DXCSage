<script lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'

// Keep the catalog view when navigating into a setup guide and back.
const catalog = reactive({
  search: '', status: 'all', workflow: '', expanded: true,
})
</script>

<script setup lang="ts">
import { useRouter } from 'vue-router'
import { get, post, put } from '../../api'
import Drawer from '../../components/Drawer.vue'
import Icon from '../../components/Icon.vue'
import StatusPill from '../../components/StatusPill.vue'
import { toast } from '../../toast'
import { workflowLabel } from '../../workflow-label'

type System = { id: number; label: string; sid: string; status: string }
type Binding = { system_id: number; status: string; health: string }
type Workflow = { name: string; description: string; enabled: boolean; durable: boolean; needs_system: boolean; bindings: Binding[] }
type Rule = { events: string[]; mode: string }
type NotificationData = { rules: (Rule & { group_id: number })[]; events: { key: string; label: string }[] }
type EmailGroup = { id: number; name: string; members: number }

const router = useRouter()
const workflows = ref<Workflow[]>([])
const systems = ref<System[]>([])
const busy = ref<'state' | 'email' | 'notifications' | { workflow: string; systemId: number } | null>(null)
const loading = ref(true)
const loadFailed = ref(false)
const confirmation = ref<Workflow>()
const stateDialog = ref<HTMLDialogElement>()

const activeSystems = computed(() => systems.value.filter(system => system.status === 'active'))
const activeIds = computed(() => new Set(activeSystems.value.map(system => system.id)))
const matching = computed(() => {
  const query = catalog.search.trim().toLowerCase()
  return workflows.value.filter(workflow =>
    (catalog.status === 'all' || workflow.enabled === (catalog.status === 'enabled')) &&
    (!query || [workflowLabel(workflow.name), workflow.name, workflow.description].some(value => value.toLowerCase().includes(query))),
  )
})
const selected = computed(() => matching.value.find(workflow => workflow.name === catalog.workflow) ?? matching.value[0])
const systemCards = computed(() => {
  const bindings = new Map(selected.value?.bindings.map(binding => [binding.system_id, binding]))
  return systems.value.map(system => ({ ...system, binding: bindings.get(system.id) }))
})
const healthLabels: Record<string, string> = { pass: 'Healthy', warn: 'Needs attention', fail: 'Failed' }

function coverage(workflow: Workflow) {
  if (!workflow.needs_system) return 'No system required'
  if (!workflow.bindings.length) return 'No systems set up'
  const configured = workflow.bindings.filter(binding => activeIds.value.has(binding.system_id)).length
  return activeSystems.value.length ? `${configured} of ${activeSystems.value.length} active systems` :
    `${workflow.bindings.length} configured · none active`
}

function guidePath(workflow: Workflow, systemId: number) {
  return `/admin/workflows/${encodeURIComponent(workflow.name)}/${systemId}`
}

async function load() {
  loading.value = true
  try {
    const [installed, registered] = await Promise.all([
      get<Workflow[]>('api/workflows'), get<System[]>('api/systems'),
    ])
    workflows.value = installed
    systems.value = registered
    loadFailed.value = false
  } catch (e) {
    loadFailed.value = true
    toast(e)
  } finally {
    loading.value = false
  }
}

function confirmState(workflow: Workflow) {
  confirmation.value = workflow
  stateDialog.value?.showModal()
}

async function setState() {
  const workflow = confirmation.value
  if (busy.value || !workflow) return
  busy.value = 'state'
  try {
    const enabled = !workflow.enabled
    await put(`api/workflows/${encodeURIComponent(workflow.name)}/state`, { enabled })
    workflow.enabled = enabled
    stateDialog.value?.close()
    toast(enabled ? 'Workflow enabled' : 'Workflow disabled')
  } catch (e) { toast(e) }
  finally { busy.value = null }
}

async function setUp(workflow: Workflow, system: System) {
  if (busy.value || system.status !== 'active' || workflow.bindings.some(binding => binding.system_id === system.id)) return
  busy.value = { workflow: workflow.name, systemId: system.id }
  try {
    await post(`api/workflows/${encodeURIComponent(workflow.name)}/systems/${system.id}`)
    if (router.currentRoute.value.path === '/admin/workflows') {
      catalog.workflow = workflow.name
      await router.push(guidePath(workflow, system.id))
    }
  }
  catch (e) { toast(e) }
  finally { busy.value = null }
}
// Email notifications: which groups get an email on which state of the workflow.
const nf = ref<{ name: string; events: NotificationData['events']; sel: Record<number, Rule> } | null>(null)
const allGroups = ref<EmailGroup[]>([])
async function openNotif(workflow: Workflow) {
  if (busy.value) return
  busy.value = 'notifications'
  try {
    const [r, groups] = await Promise.all([
      get<NotificationData>(`api/workflows/${encodeURIComponent(workflow.name)}/notifications`),
      get<EmailGroup[]>('api/email/groups'),
    ])
    allGroups.value = groups
    const sel: Record<number, Rule> = {}
    for (const x of r.rules) sel[x.group_id] = { events: [...x.events], mode: x.mode }
    nf.value = { name: workflow.name, events: r.events, sel }
  } catch (e) { toast(e) }
  finally { busy.value = null }
}
function toggleGroup(gid: number) {
  const rules = nf.value?.sel
  if (!rules) return
  if (rules[gid]) delete rules[gid]
  else rules[gid] = { events: ['completed', 'failed'], mode: 'instant' }
}
function toggleEvent(gid: number, key: string) {
  const rule = nf.value?.sel[gid]
  if (rule) rule.events = rule.events.includes(key) ? rule.events.filter(event => event !== key) : [...rule.events, key]
}
async function saveNotif() {
  const notification = nf.value
  if (!notification || busy.value) return
  busy.value = 'email'
  const rules = Object.entries(notification.sel).map(([groupId, rule]) => ({ group_id: Number(groupId), ...rule }))
  try { await put(`api/workflows/${encodeURIComponent(notification.name)}/notifications`, { rules }); toast('Email notifications saved'); nf.value = null }
  catch (e) { toast(e) }
  finally { busy.value = null }
}
onMounted(load)
</script>
<template>
  <section class="page">
    <div class="catalog-toolbar">
      <div class="catalog-search">
        <button class="btn" type="button" aria-controls="workflow-options" :aria-expanded="catalog.expanded"
                @click="catalog.expanded = !catalog.expanded">
          <Icon :name="catalog.expanded ? 'collapse' : 'expand'" />
          {{ catalog.expanded ? 'Hide workflow list' : 'Show workflow list' }}
        </button>
        <input v-model="catalog.search" class="field" type="search" aria-label="Search workflows" placeholder="Search workflows">
      </div>
      <select v-model="catalog.status" class="field" aria-label="Filter by workflow status">
        <option value="all">All statuses</option>
        <option value="enabled">Enabled</option>
        <option value="disabled">Disabled</option>
      </select>
      <output v-if="!loading && !loadFailed" class="muted catalog-count">{{ matching.length }} of {{ workflows.length }} workflows</output>
    </div>

    <div class="catalog panel" :class="{ collapsed: !catalog.expanded || !selected }">
      <div v-show="catalog.expanded && selected" id="workflow-options" class="workflow-list" role="group" aria-label="Select a workflow">
        <button v-for="workflow in matching" :key="workflow.name" type="button" class="workflow-option"
                :aria-pressed="workflow.name === selected?.name" @click="catalog.workflow = workflow.name">
          <strong>{{ workflowLabel(workflow.name) }}</strong>
          <span class="catalog-meta">
            <StatusPill :status="workflow.enabled ? 'enabled' : 'disabled'" />
            {{ coverage(workflow) }}
          </span>
        </button>
      </div>
      <article v-if="selected" class="workflow-detail">
        <header class="detail-head">
          <div>
            <h2>{{ workflowLabel(selected.name) }}</h2>
            <code class="mono muted">{{ selected.name }}</code>
          </div>
          <div class="catalog-meta">
            <StatusPill :status="selected.enabled ? 'enabled' : 'disabled'" />
            <span v-if="selected.durable" class="pill off">Long-running</span>
          </div>
        </header>
        <p class="description muted">{{ selected.description }}</p>
        <div class="detail-actions">
          <button class="btn" :disabled="!!busy" @click="openNotif(selected)">
            <span v-if="busy === 'notifications'" class="spinner" />Email notifications
          </button>
          <button class="btn" :class="{ primary: !selected.enabled }" :disabled="!!busy" @click="confirmState(selected)">
            {{ selected.enabled ? 'Disable workflow' : 'Enable workflow' }}
          </button>
        </div>

        <section class="system-setup" aria-label="System setup">
          <div class="detail-head">
            <h3>System setup</h3>
            <span class="muted">{{ coverage(selected) }}</span>
          </div>
          <p v-if="!selected.needs_system" class="muted setup-note">This workflow is available to the model once enabled.</p>
          <ul v-else-if="systemCards.length" class="system-cards" aria-label="SAP systems" role="list">
            <li v-for="system in systemCards" :key="system.id" class="system-card">
              <header>
                <h4>{{ system.label }}</h4>
                <p class="muted system-id"><code class="mono">{{ system.sid }}</code><span v-if="system.status !== 'active'"> · Inactive</span></p>
              </header>
              <dl>
                <div>
                  <dt>Setup</dt>
                  <dd><StatusPill :status="system.binding?.status" :label="system.binding?.status === 'setup' ? 'Draft' : undefined" /></dd>
                </div>
                <div>
                  <dt>Health</dt>
                  <dd><StatusPill :status="system.binding?.health === 'unknown' ? null : system.binding?.health"
                                  :label="healthLabels[system.binding?.health ?? ''] ?? 'Not checked'" /></dd>
                </div>
              </dl>
              <router-link v-if="system.binding" class="btn" :to="guidePath(selected, system.id)"
                           :aria-label="`Open setup guide for ${system.label}`" @click="catalog.workflow = selected.name">
                Open setup guide
              </router-link>
              <button v-else class="btn" type="button" :disabled="!!busy || system.status !== 'active'"
                      :aria-label="`Setup system ${system.label}`" @click="setUp(selected, system)">
                <span v-if="typeof busy === 'object' && busy?.systemId === system.id && busy.workflow === selected.name" class="spinner" />
                Setup system
              </button>
            </li>
          </ul>
          <p v-else class="muted setup-note">Register a SAP system to start setup.</p>
        </section>
      </article>
      <div v-else class="catalog-empty" role="status">
        <p v-if="loading" class="muted">Loading workflows…</p>
        <template v-else-if="loadFailed">
          <p>Could not load workflows.</p><button class="btn" @click="load">Retry</button>
        </template>
        <p v-else class="muted">{{ workflows.length ? 'No workflows match your filters.' : 'No workflows are installed.' }}</p>
      </div>
    </div>

    <dialog ref="stateDialog" class="panel state-dialog" aria-labelledby="workflow-state-title" @close="confirmation = undefined">
      <div>
        <h2 id="workflow-state-title">{{ confirmation?.enabled ? 'Disable workflow?' : 'Enable workflow?' }}</h2>
        <p v-if="confirmation" class="muted">{{ confirmation.enabled ? 'Disable' : 'Enable' }} <strong>{{ workflowLabel(confirmation.name) }}</strong> for Sage.</p>
      </div>
      <form class="detail-actions" @submit.prevent="setState">
        <button type="button" class="btn" autofocus @click="stateDialog?.close()">Cancel</button>
        <button class="btn primary" :disabled="!!busy">
          <span v-if="busy === 'state'" class="spinner" />{{ confirmation?.enabled ? 'Disable workflow' : 'Enable workflow' }}
        </button>
      </form>
    </dialog>

    <Drawer :open="!!nf" :title="nf ? `Email notifications · ${workflowLabel(nf.name)}` : ''" @close="nf = null">
      <template v-if="nf">
        <div class="callout info"><span>Tag the groups that get an email when this workflow changes state, and choose which states. Groups are made on the <router-link to="/admin/email">Email groups</router-link> page. Emails state the system, who asked and the state, never results.</span></div>
        <p v-if="!allGroups.length" class="muted">No email group exists yet.</p>
        <div class="notif">
          <div v-for="g in allGroups" :key="g.id" class="row">
            <label class="chk"><input type="checkbox" :checked="!!nf.sel[g.id]" @change="toggleGroup(g.id)"> <b>{{ g.name }}</b> <span class="help">{{ g.members }} {{ g.members === 1 ? 'person' : 'people' }}</span></label>
            <div v-if="nf.sel[g.id]" class="evs">
              <label v-for="e in nf.events" :key="e.key" class="chk"><input type="checkbox" :checked="nf.sel[g.id].events.includes(e.key)" @change="toggleEvent(g.id, e.key)"> {{ e.label }}</label>
              <label class="lbl" style="flex-basis:100%">Send<select v-model="nf.sel[g.id].mode" class="field"><option value="instant">Immediately</option><option value="hourly">As an hourly digest</option><option value="daily">As a daily digest</option></select></label>
            </div>
          </div>
        </div>
      </template>
      <template #footer><button class="btn" @click="nf = null">Cancel</button><button class="btn primary" :disabled="!!busy" @click="saveNotif"><span v-if="busy==='email'" class="spinner" />Save</button></template>
    </Drawer>
  </section>
</template>

<style scoped>
.catalog-toolbar,.catalog-search,.detail-head,.detail-actions,.catalog-meta {
  display:flex; align-items:center; gap:8px;
}
.catalog-toolbar,.detail-head,.detail-actions,.catalog-meta { flex-wrap:wrap }
.catalog-toolbar { margin-bottom:16px }
.catalog-search { flex:1 1 285px; max-width:460px; min-width:0 }
.catalog-search .field { flex:1; width:100% }
.catalog-search .btn { flex:none }
.catalog-count { margin-inline-start:auto }
.catalog { display:grid; grid-template-columns:minmax(210px, 32%) minmax(0,1fr); align-items:start }
.catalog.collapsed { grid-template-columns:minmax(0,1fr) }
.workflow-list { min-width:0; background:var(--sunken); border-right:1px solid var(--line); border-radius:6px 0 0 6px }
.workflow-option {
  display:grid; justify-items:start; gap:5px; width:100%; padding:12px 15px; text-align:left;
  border:0; border-bottom:1px solid var(--line); background:none; cursor:pointer;
}
.workflow-option:last-child { border-bottom:0 }
.workflow-option:hover { background:var(--panel) }
.workflow-option:focus-visible { outline-offset:-3px }
.workflow-option[aria-pressed=true] { background:color-mix(in srgb, var(--accent) 10%, var(--panel)); box-shadow:inset 3px 0 var(--accent) }
.workflow-option[aria-pressed=true] strong { color:var(--accent) }
.catalog-meta { color:var(--ink-2); font-size:12px }
.workflow-detail { padding:20px; min-width:0 }
.detail-head { justify-content:space-between; align-items:flex-start }
h2,h3,p { margin:0 }
.workflow-detail h2 { font-size:22px; letter-spacing:-.025em; line-height:1.25; overflow-wrap:anywhere }
.workflow-detail code { overflow-wrap:anywhere }
.description { margin-top:12px; max-width:72ch }
.detail-actions { margin-top:14px }
.system-setup { margin-top:22px; padding-top:16px; border-top:1px solid var(--line) }
.system-setup .detail-head { margin-bottom:10px; align-items:center; font-size:12px }
.system-setup h3 { font-size:15px }
.setup-note { margin-top:6px }
.system-cards {
  display:grid; grid-template-columns:repeat(auto-fit,min(100%,205px)); grid-auto-rows:1fr;
  gap:10px; margin:0; padding:0; list-style:none;
}
.system-card {
  display:grid; grid-template-rows:1fr auto auto; gap:12px; min-width:0;
  padding:14px; border:1px solid var(--line); border-radius:6px; background:var(--panel);
}
.system-card h4 { margin:0; font-size:13px; line-height:1.35; overflow-wrap:anywhere }
.system-id { margin-top:4px; font-size:12px }
.system-card dl { display:grid; gap:7px; margin:0 }
.system-card dl div { display:flex; align-items:center; justify-content:space-between; flex-wrap:wrap; gap:4px 8px }
.system-card dt { color:var(--ink-2); font-size:12px }
.system-card dd { margin:0 }
.system-card .btn { justify-content:center }
.catalog-empty { padding:18px }
.catalog-empty .btn { margin-top:8px }
.state-dialog { width:min(420px,calc(100% - 24px)); padding:18px; color:var(--ink) }
.state-dialog h2 { font-size:18px; margin-bottom:6px }
.state-dialog form { justify-content:flex-end }
.state-dialog::backdrop { background:rgb(14 16 32 / .45) }
@media (max-width:800px) {
  .catalog { grid-template-columns:minmax(0,1fr) }
  .workflow-list { display:flex; overflow:auto; border-right:0; border-bottom:1px solid var(--line); border-radius:6px 6px 0 0 }
  .workflow-option { min-width:170px; width:38%; flex:none; border-bottom:0; border-right:1px solid var(--line) }
  .workflow-detail { padding:14px }
}
@media (max-width:480px) {
  .catalog-search { flex-basis:100% }
  .catalog-search .btn { padding-inline:8px }
}
</style>
