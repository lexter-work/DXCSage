<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { get, post } from '../../api'
import Icon from '../../components/Icon.vue'
import PageSplit from '../../components/PageSplit.vue'
import StatusPill from '../../components/StatusPill.vue'
import { toast } from '../../toast'
import { workflowLabel } from '../../workflow-label'

type System = { id: number; label: string; sid?: string; status: string }
type Cell = { workflow: string; system_id: number; health: string | null }
type Matrix = { systems: System[]; workflows: string[]; cells: Cell[] }
type Health = 'pass' | 'warn' | 'fail' | 'unknown'
type Result = Health | 'unconfigured'

const statuses = {
  pass: { label: 'Pass', metric: 'Passed', order: 3 },
  warn: { label: 'Warning', metric: 'Warnings', order: 1 },
  fail: { label: 'Fail', metric: 'Failed', order: 0 },
  unknown: { label: 'Not checked', metric: 'Not checked', order: 2 },
  unconfigured: { label: 'Not set up', order: 4 },
} as const
const metricStatuses: Health[] = ['pass', 'warn', 'fail', 'unknown']
const matrix = ref<Matrix>({ systems: [], workflows: [], cells: [] })
const search = ref('')
const filter = ref<Result | 'all'>('all')
const scope = ref<number | 'compare'>()
const loading = ref(true)
const failed = ref(false)
const busy = ref<number | 'all' | null>(null)

function normalize(health: Cell['health']): Health {
  return health === 'pass' || health === 'warn' || health === 'fail' ? health : 'unknown'
}

const checks = computed(() => {
  const totals: Record<Health, number> = { pass: 0, warn: 0, fail: 0, unknown: 0 }
  const bySystem = new Map<number, { results: Map<string, Health>; issues: number }>()
  for (const { system_id, workflow, health } of matrix.value.cells) {
    const status = normalize(health)
    let system = bySystem.get(system_id)
    if (!system) {
      system = { results: new Map(), issues: 0 }
      bySystem.set(system_id, system)
    }
    system.results.set(workflow, status)
    if (status === 'warn' || status === 'fail') system.issues++
    totals[status]++
  }
  return { bySystem, totals }
})

const systems = computed(() => {
  const query = search.value.trim().toLowerCase()
  return matrix.value.systems.filter(system =>
    system.label.toLowerCase().includes(query) || system.sid?.toLowerCase().includes(query),
  )
})
const selected = computed(() => scope.value === 'compare' ? undefined :
  systems.value.find(system => system.id === scope.value) ?? systems.value[0],
)
const workflows = computed(() => matrix.value.workflows.map(id => ({ id, label: workflowLabel(id) })))
const matches = (health: Result) => filter.value === 'all' || filter.value === health
const resultFor = (systemId: number, workflow: string): Result =>
  checks.value.bySystem.get(systemId)?.results.get(workflow) ?? 'unconfigured'

const systemRows = computed(() => {
  const system = selected.value
  if (!system) return []
  return workflows.value.map(workflow => ({ ...workflow, health: resultFor(system.id, workflow.id) }))
    .filter(row => matches(row.health))
    .sort((left, right) => statuses[left.health].order - statuses[right.health].order)
})
const comparisonRows = computed(() => workflows.value.map(workflow => ({
  ...workflow,
  results: systems.value.map(system => ({ system, health: resultFor(system.id, workflow.id) })),
})).filter(row => row.results.some(result => matches(result.health))))

const quantity = (count: number, label: string) => `${count} ${label}${count === 1 ? '' : 's'}`
const guidePath = (workflow: string, systemId: number) => `/admin/workflows/${encodeURIComponent(workflow)}/${systemId}`
// Unknown checks use the neutral pill, distinct from a warning.
const pillStatus = (health: Result) => health === 'unknown' || health === 'unconfigured' ? null : health

function systemSummary(id: number) {
  const system = checks.value.bySystem.get(id)
  return system?.issues ? quantity(system.issues, 'issue') : quantity(system?.results.size ?? 0, 'setup')
}

async function load() {
  loading.value = true
  failed.value = false
  try { matrix.value = await get<Matrix>('api/health/matrix') }
  catch (error) { failed.value = true; toast(error) }
  finally { loading.value = false }
}

async function recheck(systemId: number | 'all') {
  if (busy.value !== null || loading.value) return
  busy.value = systemId
  try {
    await post('api/health/recheck', { system_id: systemId === 'all' ? null : systemId })
    matrix.value = await get<Matrix>('api/health/matrix')
    toast(systemId === 'all' ? 'Rechecked all systems' : 'System rechecked')
  } catch (error) { toast(error) }
  finally { busy.value = null }
}

onMounted(load)
</script>

<template>
  <section class="page">
    <PageSplit label="System health and workflow checks" sidebar-label="system list" :available="systems.length > 0">
      <template #search>
        <input v-model="search" class="field" type="search" aria-label="Search systems by name or SID" placeholder="Search systems">
      </template>
      <template #filters>
        <select v-model="filter" class="field health-filter" aria-label="Filter by workflow health">
          <option value="all">All health statuses</option>
          <option v-for="status in metricStatuses" :key="status" :value="status">{{ statuses[status].metric }}</option>
          <option value="unconfigured">Not set up</option>
        </select>
      </template>
      <template #actions>
        <button class="btn primary" type="button" :disabled="loading || busy !== null || !matrix.cells.length" @click="recheck('all')">
          <span v-if="busy === 'all'" class="spinner" />{{ busy === 'all' ? 'Rechecking all systems…' : 'Recheck all systems' }}
        </button>
      </template>

      <template #before>
        <section v-if="matrix.cells.length" class="health-summary" aria-labelledby="health-summary-title">
          <header class="summary-head">
            <h2 id="health-summary-title">Across all systems</h2>
            <span class="muted">{{ quantity(matrix.cells.length, 'workflow setup') }}</span>
          </header>
          <div class="health-metrics" role="group" aria-label="Filter by workflow health">
            <button v-for="status in metricStatuses" :key="status" class="panel metric" type="button"
                    :aria-pressed="filter === status" @click="filter = filter === status ? 'all' : status">
              <span><i class="status-dot" :class="status" aria-hidden="true" />{{ statuses[status].metric }}</span>
              <strong>{{ checks.totals[status] }}</strong>
            </button>
          </div>
        </section>
      </template>

      <template #sidebar>
        <h2 class="list-head" id="health-systems-title">SAP systems</h2>
        <div role="group" aria-labelledby="health-systems-title">
          <button class="system-option" type="button" :aria-pressed="scope === 'compare'" @click="scope = 'compare'">
            <strong>Compare systems</strong><small>{{ quantity(systems.length, 'system') }}</small><Icon name="chev" />
          </button>
          <button v-for="system in systems" :key="system.id" class="system-option" type="button"
                  :aria-pressed="selected?.id === system.id" @click="scope = system.id">
            <strong>{{ system.label }}</strong>
            <small>
              <template v-if="system.sid"><code class="mono">{{ system.sid }}</code> · </template>
              {{ systemSummary(system.id) }}
            </small>
            <Icon name="chev" />
          </button>
        </div>
      </template>

      <p v-if="loading" class="empty muted" role="status">Loading system health…</p>
      <div v-else-if="failed" class="panel empty" role="status">
        <p>Could not load system health.</p><button class="btn sm" type="button" @click="load">Retry</button>
      </div>
      <p v-else-if="!systems.length" class="empty muted" role="status">
        {{ matrix.systems.length ? 'No systems match your search.' : 'No systems registered yet.' }}
      </p>
      <article v-else-if="selected" class="health-detail" aria-labelledby="system-health-title">
        <header class="detail-head">
          <div>
            <h2 id="system-health-title">{{ selected.label }}</h2>
            <div class="system-meta">
              <code v-if="selected.sid" class="mono">{{ selected.sid }}</code>
              <StatusPill :status="selected.status" />
              <span>{{ quantity(checks.bySystem.get(selected.id)?.results.size ?? 0, 'workflow setup') }}</span>
            </div>
          </div>
          <button class="btn" type="button" :disabled="busy !== null || !checks.bySystem.has(selected.id)" @click="recheck(selected.id)">
            <span v-if="busy === selected.id" class="spinner" />{{ busy === selected.id ? 'Rechecking…' : 'Recheck system' }}
          </button>
        </header>
        <div class="tablewrap detail-table" tabindex="0" role="region" aria-label="Workflow health for this system">
          <table>
            <thead><tr><th scope="col">Workflow</th><th scope="col">Health</th><th scope="col">Setup guide</th></tr></thead>
            <tbody>
              <tr v-for="row in systemRows" :key="row.id">
                <td class="workflow-name">{{ row.label }}</td>
                <td><StatusPill :status="pillStatus(row.health)" :label="statuses[row.health].label" /></td>
                <td>
                  <router-link v-if="row.health !== 'unconfigured'" class="guide-link" :to="guidePath(row.id, selected.id)"
                               :aria-label="`Open setup guide for ${row.label}`">Open guide <Icon name="chev" /></router-link>
                  <span v-else class="muted">—</span>
                </td>
              </tr>
              <tr v-if="!systemRows.length"><td colspan="3" class="muted">No workflows match this health filter.</td></tr>
            </tbody>
          </table>
        </div>
        <p class="results muted" role="status">{{ quantity(systemRows.length, 'workflow') }} shown</p>
      </article>
      <article v-else class="health-detail" aria-labelledby="compare-health-title">
        <header class="detail-head">
          <div><h2 id="compare-health-title">Compare systems</h2><p class="system-meta">{{ quantity(systems.length, 'system') }}</p></div>
        </header>
        <div class="tablewrap detail-table" tabindex="0" role="region" aria-label="Workflow health matrix">
          <table class="comparison">
            <thead>
              <tr>
                <th scope="col">Workflow</th>
                <th v-for="system in systems" :key="system.id" scope="col">
                  {{ system.label }}<code v-if="system.sid" class="mono matrix-sid">{{ system.sid }}</code>
                </th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="row in comparisonRows" :key="row.id">
                <th scope="row">{{ row.label }}</th>
                <td v-for="{ system, health } in row.results" :key="system.id">
                  <span v-if="!matches(health)" class="muted">—</span>
                  <StatusPill v-else-if="health === 'unconfigured'" :status="null" :label="statuses[health].label" />
                  <router-link v-else :to="guidePath(row.id, system.id)"
                               :aria-label="`${row.label} on ${system.label}: ${statuses[health].label}. Open setup guide.`">
                    <StatusPill :status="pillStatus(health)" :label="statuses[health].label" />
                  </router-link>
                </td>
              </tr>
              <tr v-if="!comparisonRows.length"><td :colspan="systems.length + 1" class="muted">No workflows match this health filter.</td></tr>
            </tbody>
          </table>
        </div>
        <p class="results muted" role="status">{{ quantity(comparisonRows.length, 'workflow') }} shown</p>
      </article>
    </PageSplit>
  </section>
</template>

<style scoped>
h2,p { margin:0 }
.health-filter { max-width:100% }
.health-summary { margin-bottom:16px }
.summary-head { display:flex; align-items:baseline; justify-content:space-between; gap:8px; margin-bottom:7px; font-size:12px }
.summary-head h2 { font-size:13px }
.health-metrics { display:grid; grid-template-columns:repeat(4,minmax(0,1fr)); gap:10px }
.metric { display:grid; gap:3px; padding:10px 14px; text-align:start; cursor:pointer }
.metric:hover { border-color:var(--line-2) }
.metric[aria-pressed=true] { border-color:var(--accent); box-shadow:inset 0 -2px var(--accent) }
.metric span { display:flex; align-items:center; gap:7px; color:var(--ink-2); font-size:12px; font-weight:600 }
.metric strong { font-size:23px; line-height:1.15; font-variant-numeric:tabular-nums }
.status-dot { width:7px; height:7px; border-radius:50%; flex:none; background:currentColor }
.status-dot.pass { color:var(--ok) }
.status-dot.warn { color:var(--warn) }
.status-dot.fail { color:var(--red) }
:global(:root[data-theme=dark]) .status-dot.fail { color:var(--melon) }
.list-head { padding:12px 15px; border-bottom:1px solid var(--line); font-size:14px }
.system-option {
  display:grid; grid-template-columns:minmax(0,1fr) auto; gap:4px 8px; align-items:center;
  width:100%; padding:12px 15px; border:0; border-bottom:1px solid var(--line); background:none;
  text-align:start; cursor:pointer;
}
.system-option:last-child { border-bottom:0 }
.system-option:hover { background:var(--panel) }
.system-option:focus-visible { outline-offset:-3px }
.system-option[aria-pressed=true] { background:color-mix(in srgb,var(--accent) 8%,var(--panel)); box-shadow:inset 3px 0 var(--accent) }
.system-option[aria-pressed=true] strong { color:var(--accent) }
.system-option strong { overflow-wrap:anywhere; font-size:13px }
.system-option small { grid-column:1; color:var(--ink-2); font-size:12px }
.system-option svg { grid-column:2; grid-row:1/3; color:var(--ink-2) }
.detail-head,.system-meta { display:flex; align-items:center; flex-wrap:wrap; gap:8px }
.detail-head { justify-content:space-between; gap:12px; padding:17px 20px 15px }
.detail-head h2 { font-size:21px; line-height:1.25; letter-spacing:-.025em; overflow-wrap:anywhere }
.system-meta { margin-top:5px; font-size:12px; color:var(--ink-2) }
.detail-table,.results { border-top:1px solid var(--line) }
.detail-table th { background:var(--sunken) }
.detail-table th,.detail-table td { white-space:normal }
.workflow-name { font-weight:600 }
.guide-link { display:inline-flex; align-items:center; gap:4px; color:var(--accent); font-weight:600; text-decoration:none }
.guide-link:hover { text-decoration:underline }
.guide-link svg { width:13px; height:13px }
.comparison { min-width:485px }
.comparison th[scope=row] { background:var(--panel); color:var(--ink); border-color:var(--line) }
.comparison a { color:var(--accent); text-underline-offset:3px }
.matrix-sid { display:block; font-size:11px; margin-top:2px }
.results { padding:10px 20px; font-size:12px }
.empty { padding:16px }
.empty button { margin-top:8px }
@container (max-width:500px) {
  .health-metrics { grid-template-columns:repeat(2,minmax(0,1fr)); gap:8px }
  .detail-head,.results { padding-inline:12px }
}
</style>
