<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import { get } from '../../api'
import { copyText } from '../../clipboard'
import AbapSourcePanel from '../../components/AbapSourcePanel.vue'
import Icon from '../../components/Icon.vue'
import PageSplit from '../../components/PageSplit.vue'
import { toast } from '../../toast'
import { workflowLabel } from '../../workflow-label'

type System = { id: number; label: string; sid: string; status: string }
type AbapObject = { object_id: string; name: string; kind: string; used_by: string[]; title: string; summary?: string }
type Step = { title: string; text: string }
type Parameter = { name: string; type: string; optional?: boolean; note?: string }
type AbapDoc = AbapObject & {
  flow: Step[]; create: Step[]; notes: string[]
  sap_gui: { name: string; type: string; transaction: string; short_text: string }[]
  interface?: { importing: Parameter[]; exporting: Parameter[]; exceptions: string[] }
  parts: { label: string; where: string; code: string }[]
}

const route = useRoute()
const systems = ref<System[]>([])
const workflows = ref<{ name: string }[]>([])
const list = ref<AbapObject[]>([])
const doc = ref<AbapDoc | null>(null)
const search = ref('')
const listState = ref<'loading' | 'ready' | 'failed'>('loading')
const docFailed = ref(false)
const systemId = ref<number | ''>(route.query.system ? Number(route.query.system) : '')
const workflow = ref<string>(String(route.query.workflow ?? ''))
const pick = ref<string>(String(route.query.object ?? ''))
const TABS = [['flow', 'Process flow'], ['create', 'How to create it'], ['code', 'ABAP code']] as const
const tab = ref<(typeof TABS)[number][0]>(TABS.find(t => t[0] === route.query.tab)?.[0] ?? 'flow')
const queryFor = (id: number | '') => id ? `?system_id=${id}` : ''
const kindLabel = (object: AbapObject) => object.kind === 'function_group' ? 'Function group' : 'Function module'
const filtered = computed(() => {
  const query = search.value.trim().toLowerCase()
  return list.value.filter(object => (!workflow.value || object.used_by.includes(workflow.value)) &&
    (!query || [object.name, object.object_id].some(value => value.toLowerCase().includes(query))))
})
const selected = computed(() => filtered.value.find(object => object.object_id === pick.value) ?? filtered.value[0])

watch(systemId, async (id, _, onCleanup) => {
  let current = true
  onCleanup(() => { current = false })
  listState.value = 'loading'
  list.value = []
  try {
    const objects = await get<AbapObject[]>(`api/abap-objects${queryFor(id)}`)
    if (current) {
      list.value = objects
      listState.value = 'ready'
    }
  } catch (error) {
    if (current) {
      listState.value = 'failed'
      toast(error)
    }
  }
}, { immediate: true })

watch([selected, systemId], async ([object, id], _, onCleanup) => {
  doc.value = null
  docFailed.value = false
  if (!object) return
  let current = true
  onCleanup(() => { current = false })
  try {
    const result = await get<AbapDoc>(`api/abap-objects/${encodeURIComponent(object.object_id)}${queryFor(id)}`)
    if (current) doc.value = result
  } catch (error) {
    if (current) {
      docFailed.value = true
      toast(error)
    }
  }
})
onMounted(async () => {
  const [registered, installed] = await Promise.allSettled([
    get<System[]>('api/systems'), get<{ name: string }[]>('api/workflows'),
  ])
  if (registered.status === 'fulfilled') systems.value = registered.value.filter(system => system.status === 'active')
  else toast(registered.reason)
  if (installed.status === 'fulfilled') workflows.value = installed.value
  else toast(installed.reason)
})

const code = computed(() => doc.value?.parts ?? [])
function onKey(e: KeyboardEvent) {
  const i = TABS.findIndex(t => t[0] === tab.value), d = e.key === 'ArrowRight' ? 1 : e.key === 'ArrowLeft' ? -1 : 0
  if (!d) return
  e.preventDefault()
  tab.value = TABS[(i + d + TABS.length) % TABS.length][0]
  document.getElementById('tab-' + tab.value)?.focus()
}
</script>
<template>
  <section class="page">
    <PageSplit label="ABAP object catalog" sidebar-label="object list" :available="!!selected">
      <template #search>
        <input v-model="search" class="field" type="search" aria-label="Search ABAP objects by name or original ID"
               placeholder="Search ABAP objects">
      </template>
      <template #filters>
        <select v-model="systemId" class="field" aria-label="Show names for system">
          <option value="">Original IDs</option>
          <option v-for="s in systems" :key="s.id" :value="s.id">{{ s.label }} ({{ s.sid }})</option>
        </select>
        <select v-model="workflow" class="field" aria-label="Used by workflow">
          <option value="">All workflows</option>
          <option v-for="w in workflows" :key="w.name" :value="w.name">{{ workflowLabel(w.name) }}</option>
        </select>
      </template>
      <template #summary>
        <output v-if="listState === 'ready'" class="object-count muted">{{ filtered.length }} {{ filtered.length === 1 ? 'object' : 'objects' }}</output>
      </template>
      <template #sidebar>
        <h2 class="catalog-title">Object catalog</h2>
        <div role="group" aria-label="Select an ABAP object">
          <button v-for="object in filtered" :key="object.object_id" type="button" class="object-option"
                  :aria-pressed="object === selected" @click="pick = object.object_id">
            <code class="mono">{{ object.name }}</code>
            <small>{{ kindLabel(object) }}<template v-if="object.name !== object.object_id"> · ID {{ object.object_id }}</template></small>
            <Icon name="chev" />
          </button>
        </div>
      </template>
      <article v-if="doc" aria-label="Selected object">
        <header class="object-head">
          <span class="object-mark"><Icon name="abap" /></span>
          <div>
            <p class="object-kind">{{ kindLabel(doc) }}</p>
            <h2 class="object-title">{{ doc.name }}</h2>
            <p class="muted">{{ doc.summary || doc.title }}</p>
          </div>
        </header>
        <dl class="object-meta">
          <div v-if="doc.name !== doc.object_id"><dt>Original ID</dt><dd class="mono">{{ doc.object_id }}</dd></div>
          <div><dt>Used by</dt><dd>{{ doc.used_by.length ? doc.used_by.map(workflowLabel).join(' · ') : 'No installed workflow' }}</dd></div>
        </dl>
        <div class="object-tabs" role="tablist" aria-label="Documentation" @keydown="onKey">
          <button v-for="t in TABS" :id="'tab-' + t[0]" :key="t[0]" role="tab" :aria-selected="tab === t[0]" :aria-controls="'pan-' + t[0]" :tabindex="tab === t[0] ? 0 : -1" @click="tab = t[0]">{{ t[1] }}</button>
        </div>

        <div v-show="tab === 'flow'" id="pan-flow" role="tabpanel" aria-labelledby="tab-flow" class="object-body" tabindex="0">
          <h3>Execution steps</h3>
          <ol class="object-steps">
            <li v-for="(step, index) in doc.flow" :key="index">
              <span class="step-number" aria-hidden="true">{{ index + 1 }}</span><strong>{{ step.title }}</strong><p>{{ step.text }}</p>
            </li>
          </ol>
          <template v-if="doc.interface">
            <h3 class="interface-title">Interface</h3>
            <div class="tablewrap interface-table" tabindex="0" role="region" aria-label="ABAP interface"><table><thead><tr><th scope="col">Direction</th><th scope="col">Parameter</th><th scope="col">Type</th><th scope="col">Required</th></tr></thead><tbody>
              <tr v-for="p in doc.interface.importing" :key="'i' + p.name"><td>Import</td><td class="mono">{{ p.name }}</td><td class="mono">{{ p.type }}</td><td>{{ p.optional ? 'Optional' : 'Required' }}<span v-if="p.note" class="help block">{{ p.note }}</span></td></tr>
              <tr v-for="p in doc.interface.exporting" :key="'e' + p.name"><td>Export</td><td class="mono">{{ p.name }}</td><td class="mono">{{ p.type }}</td><td>{{ p.optional ? 'Optional' : '' }}<span v-if="p.note" class="help block">{{ p.note }}</span></td></tr>
              <tr v-for="x in doc.interface.exceptions" :key="x"><td>Exception</td><td class="mono">{{ x }}</td><td>—</td><td>—</td></tr>
            </tbody></table></div>
          </template>
        </div>

        <div v-show="tab === 'create'" id="pan-create" role="tabpanel" aria-labelledby="tab-create" class="object-body" tabindex="0">
          <h3>Descriptions for SAP GUI</h3>
          <ul class="gui-texts">
            <li v-for="o in doc.sap_gui" :key="o.name">
              <p><strong class="mono">{{ o.name }}</strong> <small class="muted">{{ o.type }} · {{ o.transaction }}</small></p>
              <p>{{ o.short_text }}</p>
              <button type="button" class="btn sm" :aria-label="`Copy short text of ${o.name}`" @click="copyText(o.short_text, 'Short text')">Copy</button>
            </li>
          </ul>
          <h3 class="interface-title">Creation steps</h3>
          <ol class="object-steps">
            <li v-for="(step, index) in doc.create" :key="index">
              <span class="step-number" aria-hidden="true">{{ index + 1 }}</span><strong>{{ step.title }}</strong><p>{{ step.text }}</p>
            </li>
          </ol>
          <template v-if="doc.notes.length"><h3 class="interface-title">Before you rely on it</h3><ul class="object-notes"><li v-for="(n, i) in doc.notes" :key="i">{{ n }}</li></ul></template>
        </div>

        <div v-show="tab === 'code'" id="pan-code" role="tabpanel" aria-labelledby="tab-code" class="object-body" tabindex="0">
          <p v-if="!code.length" class="muted">This object has no code. It is created empty.</p>
          <AbapSourcePanel v-for="p in code" :key="p.label" :label="p.label" :text="p.code" :paste-into="p.where"
                           :filename="`${doc.name}-${p.label.toLowerCase().replaceAll(' ', '-')}.abap`" />
        </div>
      </article>
      <p v-else class="muted object-empty" role="status">
        <template v-if="listState === 'failed'">Could not load ABAP objects.</template>
        <template v-else-if="docFailed">Could not load the selected object.</template>
        <template v-else-if="listState === 'loading' || selected">Loading ABAP documentation…</template>
        <template v-else>No ABAP objects match these filters.</template>
      </p>
    </PageSplit>
  </section>
</template>

<style scoped>
article {
  --selection:color-mix(in srgb,var(--accent) 8%,var(--panel));
  --selection-line:color-mix(in srgb,var(--accent) 24%,var(--line));
}
h2,h3,p,dl,dd { margin:0 }
select.field { max-width:100% }
.catalog-title,.object-body h3 { font-size:14px; font-weight:650 }
.catalog-title { padding:12px 15px; border-bottom:1px solid var(--line) }
.object-option {
  display:grid; grid-template-columns:minmax(0,1fr) auto; gap:4px 8px; align-items:center;
  width:100%; padding:12px 15px; border:0; border-bottom:1px solid var(--line);
  background:transparent; cursor:pointer; text-align:start;
}
.object-option:last-child { border-bottom:0 }
.object-option:hover { background:var(--panel) }
.object-option:focus-visible { outline-offset:-3px }
.object-option[aria-pressed=true] { background:color-mix(in srgb,var(--accent) 8%,var(--panel)); color:var(--accent); box-shadow:inset 3px 0 var(--accent) }
.object-option code { font-weight:600; overflow-wrap:anywhere }
.object-option small { grid-column:1; color:var(--ink-2); font-size:12px; overflow-wrap:anywhere }
.object-option svg { grid-column:2; grid-row:1/3 }
.object-head { display:grid; grid-template-columns:auto minmax(0,1fr); gap:14px; align-items:start; padding:21px 24px 17px }
.object-mark { display:grid; place-items:center; width:42px; height:42px; border:1px solid var(--selection-line); border-radius:6px; background:var(--selection); color:var(--accent) }
.object-mark svg { width:25px; height:25px }
.object-kind,.object-count { color:var(--ink-2); font-size:12px }
.object-kind { font-weight:600 }
.object-title { margin:4px 0 6px; font:650 clamp(16px,2.2vw,25px)/1.25 var(--mono); overflow-wrap:anywhere }
.object-head .muted { max-width:70ch }
.object-meta { display:flex; flex-wrap:wrap; gap:8px 24px; padding:0 24px 17px; font-size:12px }
.object-meta div { display:flex; flex-wrap:wrap; align-items:baseline; gap:4px 8px; min-width:0 }
.object-meta dt { color:var(--ink-2) }
.object-meta dd { font-weight:600; overflow-wrap:anywhere }
.object-tabs { display:flex; overflow:auto; border-block:1px solid var(--line); padding:0 16px }
.object-tabs button { flex:none; padding:10px 10px 8px; border:0; border-bottom:2px solid transparent; background:none; color:var(--ink-2); cursor:pointer; font-size:13px; font-weight:600 }
.object-tabs button[aria-selected=true] { color:var(--accent); border-color:var(--accent) }
.object-tabs button:focus-visible,.object-body:focus-visible { outline-offset:-2px }
.object-body { padding:18px 24px 23px }
.object-steps { margin:10px 0 0; padding:0; list-style:none }
.object-steps li { display:grid; grid-template-columns:24px minmax(0,1fr); gap:0 10px; position:relative; padding-bottom:15px }
.object-steps li:last-child { padding-bottom:0 }
.object-steps li:not(:last-child)::before { content:""; position:absolute; top:24px; bottom:0; left:11px; border-left:1px solid var(--selection-line) }
.step-number { display:grid; place-items:center; grid-row:span 2; width:24px; height:24px; border:1px solid var(--selection-line); border-radius:50%; background:var(--selection); color:var(--accent); font:600 11px var(--mono) }
.object-steps strong { align-self:center; font-size:13px }
.object-steps p { grid-column:2; color:var(--ink-2); font-size:13px }
.interface-title { margin-top:20px; padding-top:14px; border-top:1px solid var(--line) }
.interface-table { margin-top:7px; border:1px solid var(--line); border-radius:4px }
.interface-table td { white-space:normal; overflow-wrap:anywhere }
.gui-texts { margin:8px 0 0; padding:0; list-style:none; border:1px solid var(--line); border-radius:4px; font-size:13px }
.gui-texts li { display:grid; grid-template-columns:minmax(0,1fr) auto; gap:2px 12px; align-items:center; padding:9px 12px; overflow-wrap:anywhere }
.gui-texts li + li { border-top:1px solid var(--line) }
.gui-texts p { grid-column:1 }
.gui-texts button { grid-column:2; grid-row:1/3 }
.object-notes { margin:6px 0 0; padding-inline-start:18px; color:var(--ink-2); font-size:13px }
.object-empty { padding:16px }
@container (max-width:460px) {
  .object-head,.object-body { padding:14px }
  .object-meta { padding:0 14px 14px }
  .object-tabs { padding:0 4px }
  .object-tabs button { padding-inline:6px; font-size:12px }
}
</style>
