<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { get, post } from '../../api'
import Icon from '../../components/Icon.vue'
import StatusPill from '../../components/StatusPill.vue'
import { toast } from '../../toast'

const ORDER = { missing: 0, unknown: 1, review: 2, granted: 3 }
const STATUS_LABEL = { granted: 'Granted', missing: 'Missing', review: 'To review', unknown: 'Unknown' }
const FILTERS = { all: 'All', missing: 'Missing', review: 'To review', granted: 'Granted' }
type Status = keyof typeof ORDER
type Filter = keyof typeof FILTERS
type Row = { object: string; field: string; value: string; status: Status; source?: string; note?: string }
type WorkflowCoverage = { workflow: string; rows: Row[]; checkedAt: string | null }
type Binding = { system_id: number; label: string; sid: string }
type SystemCoverage = Binding & { client?: string; rfc_user?: string; workflows: WorkflowCoverage[] }
type Guide = {
  system: { client?: string; rfc_user?: string }
  auth_coverage: { rows: Row[]; checked_at: string | null }
}

const systems = ref<SystemCoverage[]>([])
const selectedId = ref<number>()
const status = ref<Filter>('all')
const workflow = ref('')
const search = ref('')
const loading = ref(true)
const refreshing = ref(false)
const failed = ref(false)
const unavailable = ref(0)
const request = ref({ scope: '', text: '' })
const dialog = ref<HTMLDialogElement>()
const requestField = ref<HTMLTextAreaElement>()
const copyFeedback = ref('')
const copying = ref(false)

const pending = (row: Row) => row.status !== 'granted'
const isPriority = (row: Row) => pending(row) && row.field === 'RFC_NAME' && row.value === 'SUSR_USER_AUTH_FOR_OBJ_GET'
const category = (row: Row) => row.status === 'unknown' ? 'review' : row.status
const compareRows = (a: Row, b: Row) =>
  Number(isPriority(b)) - Number(isPriority(a)) || ORDER[a.status] - ORDER[b.status] ||
  a.object.localeCompare(b.object) || a.field.localeCompare(b.field) || a.value.localeCompare(b.value)

function totals(rows: Row[]) {
  const counts = { all: rows.length, missing: 0, review: 0, granted: 0 }
  for (const row of rows) counts[category(row)]++
  return counts
}

const systemList = computed(() => systems.value.map(system => ({
  ...system,
  pending: system.workflows.reduce((total, entry) => total + entry.rows.filter(pending).length, 0),
})))
const selected = computed(() => systemList.value.find(system => system.system_id === selectedId.value))
const allWorkflows = computed(() => systems.value.flatMap(system => system.workflows))
const overall = computed(() => totals(allWorkflows.value.flatMap(entry => entry.rows)))
const latestCheck = computed(() => {
  const timestamps = allWorkflows.value.flatMap(entry => entry.checkedAt ? [Date.parse(entry.checkedAt)] : [])
  const latest = timestamps.reduce((max, time) => Number.isFinite(time) ? Math.max(max, time) : max, -Infinity)
  return Number.isFinite(latest) ? new Date(latest) : null
})
const checkTime = new Intl.DateTimeFormat(undefined, { dateStyle: 'medium', timeStyle: 'short' })
const selectedRows = computed(() => (selected.value?.workflows ?? []).flatMap(entry =>
  entry.rows.map((row, index) => ({ ...row, workflow: entry.workflow, key: `${entry.workflow}:${index}` })),
))
const matchingRows = computed(() => {
  const query = search.value.trim().toLowerCase()
  return selectedRows.value.filter(row => (!workflow.value || row.workflow === workflow.value) &&
    (!query || [row.object, row.field, row.value, row.workflow].some(value => value.toLowerCase().includes(query))))
})
const filterCounts = computed(() => totals(matchingRows.value))
const visibleRows = computed(() => matchingRows.value
  .filter(row => status.value === 'all' || status.value === category(row)).sort(compareRows))
const workflowPending = computed(() => workflow.value && selectedRows.value.some(row => row.workflow === workflow.value && pending(row)))
const metrics = computed(() => [
  { key: 'scope', label: 'SAP systems', value: systems.value.length, detail: 'Across all workflow bindings' },
  { key: 'missing', label: 'Missing', value: overall.value.missing, detail: 'Add these values' },
  { key: 'review', label: 'To review', value: overall.value.review, detail: 'Confirm unverified values' },
  { key: 'granted', label: 'Granted', value: overall.value.granted, detail: 'Reported by health checks' },
])

function selectSystem(id: number | undefined) {
  if (id === selectedId.value) return
  selectedId.value = id
  status.value = 'all'
  workflow.value = ''
  search.value = ''
}

async function load() {
  const workflows = await get<{ name: string; bindings?: Binding[] }[]>('api/workflows')
  const pairs = workflows.flatMap(entry => (entry.bindings ?? []).map(binding => ({ workflow: entry.name, binding })))
  const guides = await Promise.allSettled(pairs.map(({ workflow, binding }) =>
    get<Guide>(`api/workflows/${encodeURIComponent(workflow)}/systems/${binding.system_id}/guide`)))
  const bySystem = new Map<number, SystemCoverage>()
  guides.forEach((result, index) => {
    if (result.status === 'rejected') return
    const { workflow, binding } = pairs[index]
    const guide = result.value
    const rows = (guide.auth_coverage?.rows ?? []).filter(row => row.object)
    if (!rows.length) return
    let system = bySystem.get(binding.system_id)
    if (!system) {
      system = { ...binding, workflows: [] }
      bySystem.set(binding.system_id, system)
    }
    system.client ??= guide.system.client
    system.rfc_user ??= guide.system.rfc_user
    system.workflows.push({ workflow, rows, checkedAt: guide.auth_coverage.checked_at })
  })
  unavailable.value = guides.filter(result => result.status === 'rejected').length
  systems.value = [...bySystem.values()].sort((a, b) => a.label.localeCompare(b.label))
  if (!selected.value) selectSystem(systems.value[0]?.system_id)
  if (workflow.value && !selected.value?.workflows.some(entry => entry.workflow === workflow.value)) workflow.value = ''
  failed.value = false
}

onMounted(async () => {
  try { await load() } catch (error) { failed.value = true; toast(error) }
  finally { loading.value = false }
})

async function refresh() {
  if (refreshing.value) return
  refreshing.value = true
  try {
    await post('api/health/recheck', { system_id: null })
    await load()
    if (!unavailable.value) toast('Re-checked')
  } catch (error) { toast(error) }
  finally { refreshing.value = false }
}

// Group each authorization value once in the request, even when multiple workflows need it.
function groupLines(rows: Row[]) {
  const objects = new Map<string, Map<string, Set<string>>>()
  for (const row of rows.sort(compareRows)) {
    if (!objects.has(row.object)) objects.set(row.object, new Map())
    const fields = objects.get(row.object)!
    if (!fields.has(row.field)) fields.set(row.field, new Set())
    fields.get(row.field)!.add(row.value)
  }
  return Array.from(objects, ([object, fields]) => [
    object, ...Array.from(fields, ([field, values]) => `  ${field} = ${[...values].join(', ')}`),
  ]).flat()
}

function requestFor(system: SystemCoverage, items: WorkflowCoverage[]) {
  const rows = items.flatMap(entry => entry.rows)
  const add = rows.filter(row => row.status === 'missing')
  const confirm = rows.filter(row => category(row) === 'review')
  const out = [
    `Authorization request for RFC user ${system.rfc_user ?? '?'}`,
    `System: ${system.label} (${system.sid})${system.client ? `, client ${system.client}` : ''}`,
    `Needed by: ${items.map(entry => entry.workflow).join(', ')}.`, '',
  ]
  if (add.length) out.push(`Please add these authorization values to a role of ${system.rfc_user ?? 'the RFC user'}:`, ...groupLines(add), '')
  if (confirm.length) out.push('Please confirm the user has these authorization values:', ...groupLines(confirm), '')
  return out.join('\n').trimEnd() + '\n'
}

function prepareRequest(system?: SystemCoverage, workflowName = '') {
  const affected = (system ? [system] : systems.value).flatMap(entry => {
    const items = entry.workflows.filter(item => (!workflowName || workflowName === item.workflow) && item.rows.some(pending))
    return items.length ? [requestFor(entry, items)] : []
  })
  if (!affected.length || !dialog.value || dialog.value.open) return
  request.value = {
    scope: workflowName && system ? `Pending values for ${workflowName} on ${system.label}.`
      : system ? `Pending values for ${system.label}, across its workflows.`
        : `Pending values across ${affected.length} SAP system${affected.length === 1 ? '' : 's'}.`,
    text: affected.join('\n'),
  }
  copyFeedback.value = ''
  dialog.value.showModal()
}

async function copyRequest() {
  copying.value = true
  try {
    await navigator.clipboard.writeText(request.value.text)
    copyFeedback.value = 'Request copied.'
  } catch {
    requestField.value?.focus()
    requestField.value?.select()
    copyFeedback.value = 'Text selected. Use your keyboard shortcut to copy.'
  } finally { copying.value = false }
}
</script>

<template>
  <section class="page">
    <div class="auth-toolbar">
      <p class="auth-check muted" role="status">
        <template v-if="refreshing">Rechecking systems…</template>
        <template v-else-if="latestCheck">Last check · <time :datetime="latestCheck.toISOString()">{{ checkTime.format(latestCheck) }}</time></template>
        <template v-else-if="!loading && !failed">No authorization checks recorded</template>
      </p>
      <div class="auth-actions">
        <button class="btn" :disabled="loading || refreshing" @click="refresh">
          <span v-if="refreshing" class="spinner" />Recheck systems
        </button>
        <button class="btn primary" :disabled="refreshing || !overall.missing && !overall.review" @click="prepareRequest()">
          <Icon name="runs" />Request all systems
        </button>
      </div>
    </div>

    <p v-if="loading" class="muted" role="status">Loading authorization coverage…</p>
    <p v-else-if="failed" class="callout" role="status">Authorization coverage could not be loaded. Try rechecking the systems.</p>
    <template v-else>
      <p v-if="unavailable" class="callout auth-warning" role="status">
        Some workflow coverage could not be loaded. Counts and requests use the available results.
      </p>
      <p v-if="!selected" class="muted">
        No authorization values to display. Run a health check on a workflow’s setup page.
      </p>
      <template v-else>
        <section class="auth-metrics" aria-label="Authorization summary across all systems">
          <div v-for="metric in metrics" :key="metric.key" class="panel auth-metric">
            <p><span class="auth-dot" :class="metric.key" aria-hidden="true" />{{ metric.label }}</p>
            <strong>{{ metric.value }}</strong>
            <small>{{ metric.detail }}</small>
          </div>
        </section>

        <section class="panel auth-workspace" aria-label="System authorization coverage">
          <div class="auth-systems">
            <h2 id="auth-systems-title">SAP systems</h2>
            <div class="auth-system-list" role="group" aria-labelledby="auth-systems-title">
              <button v-for="system in systemList" :key="system.system_id" type="button" class="auth-system"
                :aria-pressed="system.system_id === selectedId" @click="selectSystem(system.system_id)">
                <span class="auth-system-name">{{ system.label }}</span>
                <span class="auth-system-count">{{ system.pending }}<span class="auth-sr-only"> values need action</span></span>
                <span class="mono muted auth-system-meta">{{ system.sid }}<template v-if="system.client"> · Client {{ system.client }}</template></span>
              </button>
            </div>
          </div>

          <div class="auth-coverage">
            <header class="auth-coverage-head">
              <div>
                <h2>{{ selected.label }}</h2>
                <p class="muted">
                  <code class="mono">{{ selected.sid }}</code>
                  <template v-if="selected.client"> · Client <code class="mono">{{ selected.client }}</code></template>
                  <template v-if="selected.rfc_user"> · RFC user <code class="mono">{{ selected.rfc_user }}</code></template>
                </p>
              </div>
              <button class="btn" :disabled="refreshing || !selected.pending" @click="prepareRequest(selected)">Prepare system request</button>
            </header>

            <div v-if="selectedRows.some(isPriority)" class="callout auth-prerequisite">
              <Icon name="alert" />
              <div><strong>Request this authorization first</strong>
                <div><code class="mono">SUSR_USER_AUTH_FOR_OBJ_GET</code> lets Sage verify the RFC user’s other authorization values.</div>
              </div>
            </div>

            <div class="auth-filters">
              <div class="auth-status-filters" role="group" aria-label="Filter by authorization status">
                <button v-for="(label, key) in FILTERS" :key="key" class="btn sm auth-filter" type="button"
                  :aria-pressed="status === key" @click="status = key">{{ label }} {{ filterCounts[key] }}</button>
              </div>
              <div class="auth-fields">
                <select v-model="workflow" class="field" aria-label="Workflow">
                  <option value="">All workflows</option>
                  <option v-for="entry in selected.workflows" :key="entry.workflow" :value="entry.workflow">{{ entry.workflow }}</option>
                </select>
                <input v-model="search" type="search" class="field" aria-label="Search authorization values" placeholder="Search values">
              </div>
              <button v-if="workflowPending" class="btn sm" :disabled="refreshing" @click="prepareRequest(selected, workflow)">Prepare workflow request</button>
            </div>

            <div class="tablewrap" tabindex="0" role="region" aria-label="Authorization values table">
              <table class="auth-table">
                <thead><tr><th scope="col">Authorization object</th><th scope="col">Field</th><th scope="col">Required value</th><th scope="col">Workflow</th><th scope="col">Status</th></tr></thead>
                <tbody>
                  <tr v-for="row in visibleRows" :key="row.key">
                    <td><code class="mono">{{ row.object }}</code></td>
                    <td><code class="mono">{{ row.field }}</code></td>
                    <td>
                      <strong class="mono">{{ row.value }}</strong>
                      <span v-if="isPriority(row)" class="auth-detail auth-priority-label">Verification prerequisite</span>
                      <span v-else-if="row.source || row.note" class="auth-detail muted">
                        <template v-if="row.source">Needed by {{ row.source }}</template><template v-if="row.source && row.note"> · </template>{{ row.note }}
                      </span>
                    </td>
                    <td><router-link class="mono" :to="`/admin/workflows/${row.workflow}/${selected.system_id}`">{{ row.workflow }}</router-link></td>
                    <td><StatusPill :class="`auth-pill-${row.status}`" :status="row.status" :label="STATUS_LABEL[row.status]" /></td>
                  </tr>
                  <tr v-if="!visibleRows.length"><td colspan="5" class="muted">No authorization values match these filters.</td></tr>
                </tbody>
              </table>
            </div>
            <p class="auth-results muted" role="status">Showing {{ visibleRows.length }} of {{ selectedRows.length }} authorization values for {{ selected.sid }}</p>
          </div>
        </section>
      </template>
    </template>

    <dialog ref="dialog" class="auth-dialog" aria-labelledby="auth-request-title" @close="copyFeedback = ''">
      <header>
        <h2 id="auth-request-title">Security request</h2>
        <button class="btn" autofocus @click="dialog?.close()">Close</button>
      </header>
      <div class="auth-dialog-body">
        <p class="muted">{{ request.scope }}</p>
        <textarea ref="requestField" class="field mono" aria-label="Authorization request text" :value="request.text" readonly />
      </div>
      <footer>
        <span class="muted" role="status">{{ copyFeedback }}</span>
        <button class="btn primary" :disabled="copying" @click="copyRequest">Copy request</button>
      </footer>
    </dialog>
  </section>
</template>

<style scoped>
.auth-toolbar,.auth-coverage-head,.auth-filters{display:flex;align-items:center;justify-content:space-between;gap:8px 16px;flex-wrap:wrap}
.auth-toolbar{margin-bottom:18px}
.auth-check,.auth-coverage-head p{margin:0;font-size:12px}
.auth-actions,.auth-fields,.auth-status-filters{display:flex;align-items:center;gap:8px;flex-wrap:wrap}
.auth-actions{justify-content:flex-end;margin-inline-start:auto}
.auth-warning{margin:0 0 16px}
.auth-metrics{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:12px;margin-bottom:20px}
.auth-metric{padding:12px 16px}
.auth-metric p{display:flex;align-items:center;gap:7px;margin:0;color:var(--ink-2);font-size:12px;font-weight:600}
.auth-metric strong{display:block;margin:2px 0;font-size:26px;line-height:1.2;font-variant-numeric:tabular-nums;letter-spacing:-.035em}
.auth-metric small{color:var(--ink-2);font-size:11px}
.auth-dot{width:7px;height:7px;border-radius:50%;background:currentColor;flex:none}
.auth-dot.scope{color:var(--accent)}
.auth-dot.missing{color:var(--red)}
.auth-dot.review{color:var(--warn)}
.auth-dot.granted{color:var(--ok)}
.auth-workspace{display:grid;grid-template-columns:minmax(154px,22%) minmax(0,1fr)}
.auth-systems{min-width:0;padding:15px 10px;background:var(--sunken);border-inline-end:1px solid var(--line);border-radius:6px 0 0 6px}
.auth-systems h2{margin:0 8px 10px;font-size:14px}
.auth-system-list{display:grid;gap:5px}
.auth-system{display:grid;grid-template-columns:minmax(0,1fr) auto;gap:3px 5px;align-items:center;width:100%;padding:9px 8px;border:1px solid transparent;border-radius:4px;background:transparent;text-align:start;cursor:pointer}
.auth-system:hover{background:var(--accent-soft)}
.auth-system[aria-pressed="true"]{background:color-mix(in srgb,var(--accent) 8%,var(--panel));border-color:color-mix(in srgb,var(--accent) 25%,var(--panel));box-shadow:inset 3px 0 var(--accent)}
.auth-system[aria-pressed="true"] .auth-system-name{color:var(--accent)}
.auth-system-name{font-size:13px;font-weight:650;overflow-wrap:anywhere}
.auth-system-meta{grid-column:1/-1;font-size:11px}
.auth-system-count{position:relative;min-width:20px;padding-inline:4px;border-radius:12px;background:var(--warn-soft);color:var(--warn);text-align:center;font-size:11px;font-weight:650}
.auth-sr-only{position:absolute;width:1px;height:1px;padding:0;overflow:hidden;clip-path:inset(50%);white-space:nowrap}
.auth-coverage{min-width:0}
.auth-coverage-head{align-items:flex-start;padding:16px 18px 13px}
.auth-coverage-head h2{margin:0 0 4px;font-size:20px;line-height:1.2;letter-spacing:-.025em}
.auth-prerequisite{margin:0 18px 12px}
.auth-prerequisite code{overflow-wrap:anywhere}
.auth-filters{padding:0 18px 11px}
.auth-status-filters{gap:4px}
.auth-filter{background:transparent;border-color:transparent;font-weight:500}
.auth-filter[aria-pressed="true"]{color:var(--accent);background:color-mix(in srgb,var(--accent) 8%,var(--panel));border-color:color-mix(in srgb,var(--accent) 22%,var(--panel));font-weight:650}
.auth-fields{max-width:100%}
.auth-fields .field{height:32px;max-width:100%;font-size:12px}
.auth-fields input{width:150px}
.auth-fields select{width:165px}
.auth-table th{background:var(--sunken);border-top:1px solid var(--line)}
.auth-table th,.auth-table td{padding:9px 11px;vertical-align:top}
.auth-table th:first-child,.auth-table td:first-child{padding-inline-start:18px}
.auth-table td{white-space:normal}
.auth-table .mono{overflow-wrap:anywhere}
.auth-table td:nth-child(3){min-width:155px}
.auth-table a{color:var(--accent)}
.auth-detail{display:block;margin-top:2px;font-size:11px}
.auth-priority-label{color:var(--warn);font-weight:650}
.auth-table .auth-pill-missing{background:color-mix(in srgb,var(--red) 12%,var(--panel));color:#a43408}
:global(:root[data-theme="dark"]) .auth-table .auth-pill-missing{color:var(--melon)}
.auth-table .auth-pill-unknown{background:var(--sunken);color:var(--ink-2);border:1px solid var(--line)}
.auth-results{margin:0;padding:9px 18px;border-top:1px solid var(--line);font-size:11px}
.auth-dialog{padding:0;width:min(560px,calc(100% - 28px));border:1px solid var(--line-2);border-radius:6px;background:var(--panel);color:var(--ink);box-shadow:var(--shadow)}
.auth-dialog::backdrop{background:rgb(14 16 32 / .55)}
.auth-dialog header,.auth-dialog footer{display:flex;align-items:center;justify-content:space-between;gap:10px;padding:14px 18px}
.auth-dialog header{border-bottom:1px solid var(--line)}
.auth-dialog h2{margin:0;font-size:18px}
.auth-dialog-body{padding:12px 18px 0}
.auth-dialog-body p{margin:0 0 8px}
.auth-dialog-body textarea{display:block;width:100%;height:240px;max-height:45vh;padding:8px;resize:vertical}
.auth-dialog footer span{font-size:12px}

@media (max-width:600px){
  .auth-metrics{grid-template-columns:repeat(2,minmax(0,1fr));gap:8px;margin-bottom:14px}
  .auth-metric{padding:9px 11px}
  .auth-workspace{display:block}
  .auth-systems{border-inline-end:0;border-bottom:1px solid var(--line);border-radius:6px 6px 0 0}
  .auth-systems h2{margin-inline:0}
  .auth-system-list{display:flex;overflow-x:auto;padding:3px;scroll-padding:3px}
  .auth-system{width:auto;min-width:132px;max-width:220px;flex:none}
  .auth-coverage-head,.auth-filters,.auth-results{padding-inline:11px}
  .auth-prerequisite{margin-inline:11px}
  .auth-fields{width:100%}
  .auth-fields select{width:135px}
  .auth-fields input{flex:1;min-width:100px;width:auto}
}
</style>
