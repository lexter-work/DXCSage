<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useRoute } from 'vue-router'
import { get, post, put } from '../../api'
import AbapSourcePanel from '../../components/AbapSourcePanel.vue'
import StatusPill from '../../components/StatusPill.vue'
import Icon from '../../components/Icon.vue'
import Drawer from '../../components/Drawer.vue'
import { toast } from '../../toast'
import { workflowLabel } from '../../workflow-label'

type SourcePart = { label: string; filename: string; code: string; where: string }
const source = ref<{ name: string; parts: SourcePart[] } | null>(null)
const sourceIndex = ref(0)
const sourcePart = computed(() => source.value?.parts[sourceIndex.value])

function openSource(name: string, parts: SourcePart[]) {
  sourceIndex.value = 0
  source.value = { name, parts }
}
const busy = ref<string | null>(null)

const { name, systemId } = useRoute().params as { name: string; systemId: string }
const base = `api/workflows/${name}/systems/${systemId}`
const guide = ref<any | null>(null), wf = ref<any | null>(null), binding = ref<any | null>(null), values = ref<Record<string, string>>({})

const GROUPS: [string, string[]][] = [['Connection', ['reachable', 'login', 'ssh_login']], ['Files on the host', ['file_readable']], ['Function modules', ['fm_exists', 'fm_authorized']], ['Tables', ['table_readable']], ['Authorizations', ['auth_declared', 'auth_coverage']], ['Settings', ['setting']]]
const grouped = computed(() => GROUPS.map(([label, kinds]) => [label, (guide.value?.steps ?? []).filter((s: any) => kinds.includes(s.kind))] as const).filter(([, l]) => l.length))
const total = computed(() => guide.value?.steps.length ?? 0)
const passed = computed(() => (guide.value?.steps ?? []).filter((s: any) => s.status === 'pass').length)
const checked = computed(() => (guide.value?.steps ?? []).some((s: any) => s.status))
const firstBad = computed(() => (guide.value?.steps ?? []).find((s: any) => ['fail', 'blocked'].includes(s.status)))
const canEnable = computed(() => !!binding.value && (!total.value || checked.value) && !firstBad.value)
const headline = computed(() => {
  if (!binding.value) return 'Set up this workflow on the system before enabling it.'
  if (!total.value) return binding.value.status === 'enabled' ? 'Enabled on this system.' : 'Ready to enable.'
  if (!checked.value) return 'Not checked yet. Run the health check to see what is missing.'
  const progress = `${passed.value} of ${total.value} checks passed.`
  if (firstBad.value) return `${progress} Resolve the failed or blocked checks, then recheck.`
  return `${progress} ${binding.value.status === 'enabled' ? 'Enabled on this system.' : 'Ready to enable.'}`
})

// Valid values read from the system for settings that support a lookup (for example the report variants).
const opts = ref<Record<string, { loading: boolean; list: string[]; error: string | null }>>({})
async function loadOptions(key: string) {
  opts.value[key] = { loading: true, list: [], error: null }
  try {
    const r = await get<{ options: string[]; error: string | null }>(`${base}/settings/${key}/options`)
    opts.value[key] = { loading: false, list: r.options, error: r.error }
  } catch (e: any) { opts.value[key] = { loading: false, list: [], error: e?.detail ?? String(e) } }
}
const lookup = (key: string) => opts.value[key]
const missing = (key: string) => !!values.value[key] && !!lookup(key) && !lookup(key).error && !lookup(key).list.includes(values.value[key])

// Custom ABAP objects have a fixed ID (abap_object_id). A system may name them differently; the ID stays the reference.
const names = ref<Record<string, string>>({}), nameErr = ref<Record<string, string>>({}), savingNames = ref(false)
const mutating = computed(() => !!busy.value || savingNames.value)
const NAME_ERR: Record<string, string> = {
  bad_abap_name: 'Use letters, digits and underscores, starting with a letter (an optional /NAMESPACE/ prefix is allowed), up to 30 characters.',
  name_in_use: 'Another object on this system already has this name.',
  unknown_object: 'This object is not used by any workflow.',
}
const dirtyObjects = computed(() => (guide.value?.abap_objects ?? []).filter((o: any) => (names.value[o.object_id] ?? '').trim().toUpperCase() !== o.name))
async function saveNames() {
  if (mutating.value) return
  nameErr.value = {}; savingNames.value = true
  const failed: Record<string, string> = {}
  const changes = dirtyObjects.value.map((object: any) => ({ id: object.object_id, name: names.value[object.object_id] }))
  try {
    for (const change of changes) {
      try { await put(`api/systems/${systemId}/abap-names`, { object_id: change.id, name: change.name }) }
      catch (e: any) {
        nameErr.value[change.id] = NAME_ERR[e?.detail] ?? e?.detail ?? 'Could not save this name.'
        failed[change.id] = change.name
      }
    }
    await load()
    Object.assign(names.value, failed)
    if (!Object.keys(failed).length) toast('Names saved. Health was checked again with them.')
  } catch (e) {
    toast(e)
  } finally {
    savingNames.value = false
  }
}

async function load() {
  const [details, workflows] = await Promise.all([get(`${base}/guide`), get<any[]>('api/workflows')])
  guide.value = details
  names.value = Object.fromEntries(guide.value.abap_objects.map((o: any) => [o.object_id, o.name]))
  wf.value = workflows.find(w => w.name === name)
  binding.value = wf.value?.bindings.find((b: any) => String(b.system_id) === systemId)
  values.value = { ...(binding.value?.settings ?? {}) }
  for (const s of wf.value?.settings ?? []) if (s.lookup && !opts.value[s.key]) void loadOptions(s.key)
}
async function saveSettings() {
  if (mutating.value) return
  busy.value = 'settings'
  try { await put(base, { settings: values.value }); toast('Settings saved'); await load() }
  catch (e) { toast(e) } finally { busy.value = null }
}
async function check() {
  if (mutating.value) return
  busy.value = 'check'
  try { await post(`${base}/check`); await load() }
  catch (e) { toast(e) } finally { busy.value = null }
}
async function enable() {
  if (mutating.value || !canEnable.value) return
  busy.value = 'enable'
  try { await post(`${base}/enable`); toast('Enabled'); await load() }
  catch (e) {
    toast(e)
    // The enable endpoint runs a fresh check even when it rejects the request.
    await load().catch(toast)
  } finally { busy.value = null }
}
async function disable() {
  if (mutating.value) return
  busy.value = 'disable'
  try { await post(`${base}/disable`); await load() } finally { busy.value = null }
}
async function copyMarkdown() {
  try { await navigator.clipboard.writeText(await get(`${base}/guide?format=markdown`)); toast('Guide copied as Markdown') } catch (e) { toast(e) }
}
async function copyAuth() {
  const rows = (guide.value?.auth_table ?? []).map((r: string[]) => r.join('\t')).join('\n')
  try { await navigator.clipboard.writeText('Object\tField\tValue\n' + rows); toast('Authorization table copied') } catch (e) { toast(e) }
}

// Authorization values the workflow needs, compared with the RFC user (filled by the health check).
const ORDER: Record<string, number> = { missing: 0, unknown: 1, review: 2, granted: 3 }
const STATUS_LABEL: Record<string, string> = { granted: 'Granted', missing: 'Missing', review: 'To review', unknown: 'Unknown' }
const cov = computed(() => (guide.value?.auth_coverage?.rows ?? []) as any[])
const covValues = computed(() => cov.value.filter(r => r.object))
const covNotes = computed(() => cov.value.filter(r => !r.object))
const count = (s: string) => covValues.value.filter(r => r.status === s).length
const needAction = computed(() => covValues.value.filter(r => r.status !== 'granted'))
const showGranted = ref(false)
const shown = computed(() => [...covValues.value].filter(r => showGranted.value || r.status !== 'granted' || !needAction.value.length)
  .sort((a, b) => ORDER[a.status] - ORDER[b.status] || a.object.localeCompare(b.object) || a.field.localeCompare(b.field)))

/** One request for the security team: every missing value now, grouped by object, instead of one blocker per run. */
function requestText(): string {
  const lines = (rows: any[]) => {
    const byObj: Record<string, Record<string, string[]>> = {}
    for (const r of rows) { const f = ((byObj[r.object] ??= {})[r.field] ??= []); if (!f.includes(r.value)) f.push(r.value) }
    return Object.entries(byObj).flatMap(([o, fs]) => [o, ...Object.entries(fs).map(([f, v]) => `  ${f} = ${v.join(', ')}`)])
  }
  const s = guide.value.system
  const add = covValues.value.filter(r => r.status === 'missing')
  const confirm = covValues.value.filter(r => r.status === 'unknown' || r.status === 'review')
  const out = [`Authorization request for RFC user ${s.rfc_user}`, `System: ${s.label} (${s.sid}), client ${s.client}`,
    `Needed by: workflow ${guide.value.workflow}, which calls custom function modules over RFC.`, '']
  if (add.length) out.push(`Please add these authorization values to a role of ${s.rfc_user}:`, ...lines(add), '')
  if (confirm.length) out.push('Please confirm the user has these (they could not be verified, or the value is decided at run time):', ...lines(confirm), '')
  if (covNotes.value.length) out.push('Calls the scan could not follow, so checks behind them are not listed:', ...covNotes.value.map(n => `  ${n.value}`), '')
  return out.join('\n').trimEnd() + '\n'
}
async function copyRequest() {
  try { await navigator.clipboard.writeText(requestText()); toast('Request copied. Paste it into your ticket for the security team.') } catch (e) { toast(e) }
}
onMounted(() => load().catch(toast))
</script>
<template>
  <section v-if="guide" class="page">
    <div class="guide-toolbar">
      <router-link class="back-link" to="/admin/workflows">← Back to workflows</router-link>
      <div class="guide-actions">
        <button class="btn" @click="copyMarkdown">Copy guide as Markdown</button>
        <button class="btn" :class="{ primary: !canEnable }" :disabled="mutating" @click="check">
          <span v-if="busy === 'check'" class="spinner" />Run health check
        </button>
        <button v-if="binding?.status !== 'enabled'" class="btn" :class="{ primary: canEnable }" :disabled="mutating || !canEnable" @click="enable">
          <span v-if="busy === 'enable'" class="spinner" />Enable on this system
        </button>
        <button v-else class="btn danger" :disabled="mutating" @click="disable">
          <span v-if="busy === 'disable'" class="spinner" />Disable on this system
        </button>
      </div>
    </div>

    <section class="panel guide-overview" aria-label="Setup overview">
      <div class="overview-head">
        <div>
          <h2>{{ workflowLabel(guide.workflow) }}</h2>
          <p class="muted">{{ guide.system.label }} ({{ guide.system.sid }}) · Client {{ guide.system.client }} · RFC user <code class="mono">{{ guide.system.rfc_user }}</code></p>
        </div>
        <div class="overview-status">
          <StatusPill :status="binding?.status" :label="binding?.status === 'setup' ? 'Draft' : undefined" />
          <StatusPill :status="binding?.health" :label="!binding || binding.health === 'unknown' ? 'Not checked' : binding.health === 'pass' ? 'Healthy' : binding.health === 'warn' ? 'Needs attention' : undefined" />
        </div>
      </div>
      <p class="guide-progress-copy" role="status">{{ headline }}</p>
      <progress v-if="total" class="guide-progress" :value="passed" :max="total" aria-label="Prerequisite checks passed" />
    </section>

    <div class="guide">
      <section class="panel prerequisite-checks">
        <h2>Prerequisite checks</h2>
        <p v-if="!grouped.length" class="muted checks-empty">This workflow has no prerequisite checks.</p>
        <template v-for="[group, list] in grouped" :key="group">
          <h3 class="sgroup">{{ group }}</h3>
          <div v-for="(s, i) in list" :key="group + i" class="req" :class="s.status === 'pass' ? 'pass' : s.status === 'warn' ? 'warn' : s.status ? 'fail' : 'none'">
            <span class="mark"><Icon :name="s.status === 'pass' ? 'check' : s.status ? 'alert' : 'chev'" /></span>
            <strong class="t">{{ s.title || s.name || s.key || s.kind }}</strong>
            <StatusPill :status="s.status" :label="!s.status ? 'Not checked' : s.status === 'pass' ? 'Passed' : s.status === 'warn' ? 'Needs attention' : undefined" />
            <span v-if="s.key && s.name !== s.key" class="x mono" style="font-size:12px">Object ID {{ s.key }}</span>
            <span class="x">{{ s.text }}</span>
            <span v-if="s.message" class="m">Last check: {{ s.message }}</span>
            <span v-if="s.source_parts?.length" class="x">
              <button type="button" class="btn sm" @click="openSource(s.name, s.source_parts)">ABAP source</button>
            </span>
            <details v-if="s.source_text">
              <summary>Setup notes and examples</summary>
              <ul v-if="s.source_parts?.length" class="source-targets">
                <li v-for="part in s.source_parts" :key="part.filename"><strong>{{ part.label }}</strong> · {{ part.where }}</li>
              </ul>
              <pre class="guide-reference">{{ s.source_text }}</pre>
            </details>
            <span v-if="s.kind === 'setting' && s.key && wf?.settings.length" class="x"><button class="btn sm" style="margin-top:6px" :disabled="mutating" @click="($refs['set_' + s.key] as any)?.[0]?.focus()">Set {{ s.key.replace(/_/g, ' ') }}</button></span>
          </div>
        </template>
      </section>
      <div class="gside">
        <div v-if="guide.abap_objects.length" class="sidecard"><h3>Object names on this system</h3>
          <form class="in" @submit.prevent="saveNames">
            <p class="help" style="margin:0"><router-link :to="{ path: '/admin/abap', query: { system: systemId } }">Process flow, code and how to create each object</router-link></p>
            <p class="help" style="margin:0">Each custom ABAP object has a fixed ID. If this system names it differently, enter that name. Sage calls and checks the system's name and keeps the ID. This applies to every workflow on this system.</p>
            <div v-for="o in guide.abap_objects" :key="o.object_id" class="lbl">
              <label :for="'an-' + o.object_id">{{ o.kind === 'function_group' ? 'Function group' : 'Function module' }} · ID <span class="mono">{{ o.object_id }}</span></label>
              <div class="rowx">
                <input :id="'an-' + o.object_id" v-model="names[o.object_id]" class="field mono" style="flex:1;min-width:0" maxlength="30" autocapitalize="characters"
                       spellcheck="false" autocomplete="off" :disabled="mutating" :aria-invalid="!!nameErr[o.object_id]" :aria-describedby="nameErr[o.object_id] ? 'ane-' + o.object_id : undefined">
                <button v-if="names[o.object_id] !== o.object_id" type="button" class="btn sm ghost" :disabled="mutating" @click="names[o.object_id] = o.object_id">Use ID</button>
              </div>
              <span v-if="nameErr[o.object_id]" :id="'ane-' + o.object_id" class="help bad" role="alert">{{ nameErr[o.object_id] }}</span>
            </div>
            <div><button class="btn sm" :disabled="!dirtyObjects.length || mutating"><span v-if="savingNames" class="spinner" />Save names</button></div>
          </form></div>
        <div v-if="wf?.settings.length" class="sidecard"><h3>Settings for this system</h3><form class="in" @submit.prevent="saveSettings">
          <label v-for="s in wf.settings" :key="s.key" class="lbl">{{ s.label }}
            <select v-if="s.lookup && lookup(s.key) && !lookup(s.key).error" :ref="'set_' + s.key" v-model="values[s.key]" class="field mono" :disabled="mutating || lookup(s.key).loading">
              <option value="">{{ lookup(s.key).loading ? 'Reading variants from SAP…' : lookup(s.key).list.length ? 'Choose a variant' : 'No variants found' }}</option>
              <option v-if="missing(s.key)" :value="values[s.key]">{{ values[s.key] }} (not found on this system)</option>
              <option v-for="o in lookup(s.key).list" :key="o" :value="o">{{ o }}</option>
            </select>
            <input v-else :ref="'set_' + s.key" v-model="values[s.key]" class="field mono" :disabled="mutating">
            <span class="help">{{ s.description }}</span>
            <span v-if="s.lookup && lookup(s.key)?.error" class="help bad">Could not read the list from SAP ({{ lookup(s.key).error }}). Type the name instead.</span>
            <span v-else-if="s.lookup && lookup(s.key) && !lookup(s.key).loading && !lookup(s.key).list.length" class="help">No variant exists for RC_COLLECT_ANALYSIS_DATA on this system. Create one in SA38, then reload.</span>
            <span v-if="missing(s.key)" class="help bad">This variant is not on the system. The workflow will fail until it exists.</span>
            <button v-if="s.lookup" type="button" class="btn sm" style="justify-self:start" :disabled="mutating || lookup(s.key)?.loading" @click="loadOptions(s.key)"><span v-if="lookup(s.key)?.loading" class="spinner" />Reload from SAP</button>
          </label>
          <div><button class="btn sm" :disabled="mutating"><span v-if="busy==='settings'" class="spinner" />Save settings</button></div></form></div>
        <div v-if="covValues.length" class="sidecard"><h3>Authorizations for the RFC user<span class="sp" />
            <button class="btn sm" :disabled="!needAction.length" @click="copyRequest">Copy request for security</button></h3>
          <div class="in" style="padding-bottom:0">
            <p class="authsum"><b>{{ count('missing') }}</b> missing · <b>{{ count('unknown') + count('review') }}</b> to review · <b>{{ count('granted') }}</b> granted</p>
            <p class="help" style="margin:0">All values this workflow needs on {{ guide.system.label }}, compared with {{ guide.system.rfc_user }} when the health check last ran. Send the missing ones in one request.</p>
            <label v-if="needAction.length && count('granted')" class="chk"><input v-model="showGranted" type="checkbox"> Show the {{ count('granted') }} granted values</label>
          </div>
          <div class="tablewrap"><table><thead><tr><th>Object</th><th>Field</th><th>Value</th><th>Status</th></tr></thead><tbody>
            <tr v-for="(r, i) in shown" :key="i">
              <td class="mono">{{ r.object }}</td><td class="mono">{{ r.field }}</td>
              <td><span class="mono">{{ r.value }}</span><span v-if="r.source" class="help block">Needed by {{ r.source }}<template v-if="r.note"> · {{ r.note }}</template></span></td>
              <td><StatusPill :status="r.status" :label="STATUS_LABEL[r.status]" /></td></tr></tbody></table></div>
          <div v-if="covNotes.length" class="in" style="padding-top:8px"><span class="help"><b>Not followed by the scan</b> (checks behind these calls are not listed):</span>
            <span v-for="(n, i) in covNotes" :key="i" class="help mono block">{{ n.value }}</span></div>
          <div class="in" style="padding-top:8px"><span class="help">Granted is checked per field, not per authorization, so a missing value is reliable and a granted one is optimistic. Values read from the system's own checks come from <span class="mono">ZFM_AUTH_REQ_LIST</span>.</span></div></div>
        <div v-else class="sidecard"><h3>Authorizations for the RFC user's role<span class="sp" /><button class="btn sm ghost" @click="copyAuth">Copy</button></h3>
          <div class="tablewrap"><table><thead><tr><th>Object</th><th>Field</th><th>Value</th></tr></thead><tbody>
            <tr v-for="(r, i) in guide.auth_table" :key="i"><td class="mono">{{ r[0] }}</td><td class="mono">{{ r[1] }}</td><td class="mono">{{ r[2] }}</td></tr></tbody></table></div>
          <div class="in" style="padding-top:8px"><span class="help">Run the health check to compare these with the RFC user and list everything that is missing.</span></div></div>
      </div>
    </div>

    <Drawer :open="!!source" :title="source ? `ABAP source (${source.name})` : ''" mono view-only fill-body @close="source = null">
      <label v-if="source && source.parts.length > 1" class="source-select lbl">
        Source section
        <select v-model="sourceIndex" class="field">
          <option v-for="(part, index) in source.parts" :key="part.filename" :value="index">{{ part.label }}</option>
        </select>
      </label>
      <AbapSourcePanel v-if="sourcePart" :key="sourcePart.filename" :label="sourcePart.label"
                       :text="sourcePart.code" :filename="sourcePart.filename" fill />
    </Drawer>
  </section>
</template>

<style scoped>
.guide-toolbar,.guide-actions,.overview-head,.overview-status {
  display:flex; align-items:center; flex-wrap:wrap; gap:8px;
}
.guide-toolbar,.overview-head { justify-content:space-between }
.guide-toolbar { margin-bottom:14px }
.back-link { color:var(--accent); font-weight:600; text-decoration:none }
.back-link:hover { text-decoration:underline }
.guide-overview { padding:16px 18px; margin-bottom:16px }
.overview-head { align-items:flex-start }
.overview-head h2 { margin:0 0 3px; font-size:20px; letter-spacing:-.025em; overflow-wrap:anywhere }
.overview-head p,.guide-progress-copy { margin:0 }
.guide-progress-copy { padding-top:12px }
.guide-progress { display:block; width:100%; height:6px; margin-top:10px; accent-color:var(--accent) }
.guide { gap:16px }
.guide .gside { display:grid; gap:16px }
.sidecard h3 { flex-wrap:wrap }
.prerequisite-checks { min-width:0 }
.prerequisite-checks h2 { margin:0; padding:13px 16px; font-size:15px }
.checks-empty { margin:0; padding:0 16px 13px }
.sgroup { margin:0; padding:8px 16px; border-top:1px solid var(--line); background:var(--sunken) }
.req { padding:12px 16px; margin:0; border-radius:0; border-bottom:0 }
.req .t { font-family:var(--sans); font-weight:600; overflow-wrap:anywhere }
.req .x,.req .m { overflow-wrap:anywhere }
.source-targets { margin:8px 0; padding-inline-start:20px; font-size:12.5px }
.req .guide-reference { background:none; border:0; padding:0; white-space:pre-wrap; overflow-wrap:anywhere }
.source-select { align-self:flex-start }
@media (max-width:1000px) {
  .guide .gside { position:static }
}
@media (max-width:480px) {
  .guide-toolbar .btn { padding-inline:8px }
  .req { column-gap:6px; padding-inline:10px }
}
</style>
