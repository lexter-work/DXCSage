<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { get, post } from '../../api'
import StatusPill from '../../components/StatusPill.vue'
import { toast } from '../../toast'

const ORDER: Record<string, number> = { missing: 0, unknown: 1, review: 2, granted: 3 }
const STATUS_LABEL: Record<string, string> = { granted: 'Granted', missing: 'Missing', review: 'To review', unknown: 'Unknown' }

type Row = { object: string; field: string; value: string; status: string; source?: string; note?: string }
type WfBlock = { workflow: string; rows: Row[] }
type SysBlock = { system_id: number; label: string; sid: string; client?: string; rfc_user?: string; workflows: WfBlock[] }

const loading = ref(true)
const refreshing = ref(false)
const systems = ref<SysBlock[]>([])

async function load() {
  const workflows = await get<any[]>('api/workflows')
  const bySystem = new Map<number, SysBlock>()
  const pairs = workflows.flatMap(wf => (wf.bindings ?? []).map((b: any) => ({ wf, b })))
  const guides = await Promise.all(pairs.map(({ wf, b }) =>
    get<any>(`api/workflows/${wf.name}/systems/${b.system_id}/guide`).catch(() => null)))
  pairs.forEach(({ wf, b }, i) => {
    const guide = guides[i]
    const rows: Row[] = (guide?.auth_coverage?.rows ?? []).filter((r: any) => r.object)
    if (!rows.length) return
    let sys = bySystem.get(b.system_id)
    if (!sys) bySystem.set(b.system_id, sys = { system_id: b.system_id, label: b.label, sid: b.sid, client: guide?.system?.client, rfc_user: guide?.system?.rfc_user, workflows: [] })
    if (!sys.rfc_user) { sys.client = guide?.system?.client; sys.rfc_user = guide?.system?.rfc_user }
    sys.workflows.push({ workflow: wf.name, rows })
  })
  systems.value = [...bySystem.values()].sort((a, b) => a.label.localeCompare(b.label))
}
onMounted(async () => {
  try { await load() } catch (e) { toast(e) } finally { loading.value = false }
})
async function refresh() {
  refreshing.value = true
  try { await post('api/health/recheck', { system_id: null }); await load(); toast('Re-checked') }
  catch (e) { toast(e) }
  finally { refreshing.value = false }
}

const isPriority = (r: Row) => r.field === 'RFC_NAME' && r.value === 'SUSR_USER_AUTH_FOR_OBJ_GET'
const sorted = (rows: Row[]) => [...rows].sort((a, b) => Number(isPriority(b)) - Number(isPriority(a)) || ORDER[a.status] - ORDER[b.status] || a.object.localeCompare(b.object) || a.field.localeCompare(b.field))
const count = (rows: Row[], s: string) => rows.filter(r => r.status === s).length
const needsAction = (rows: Row[]) => rows.some(r => r.status !== 'granted')

/** One request for the security team: every value not yet granted, grouped by object. */
function groupLines(rows: Row[]): string[] {
  const byObj: Record<string, Record<string, string[]>> = {}
  for (const r of rows) { const f = ((byObj[r.object] ??= {})[r.field] ??= []); if (!f.includes(r.value)) f.push(r.value) }
  return Object.entries(byObj).flatMap(([o, fs]) => [o, ...Object.entries(fs).map(([f, v]) => `  ${f} = ${v.join(', ')}`)])
}
function requestFor(sys: SysBlock, items: { workflow: string; rows: Row[] }[]): string {
  const add = items.flatMap(i => i.rows.filter(r => r.status === 'missing'))
  const confirm = items.flatMap(i => i.rows.filter(r => r.status === 'unknown' || r.status === 'review'))
  const out = [`Authorization request for RFC user ${sys.rfc_user ?? '?'}`, `System: ${sys.label} (${sys.sid})${sys.client ? `, client ${sys.client}` : ''}`,
    `Needed by: ${items.map(i => i.workflow).join(', ')}.`, '']
  if (add.length) out.push(`Please add these authorization values to a role of ${sys.rfc_user ?? 'the RFC user'}:`, ...groupLines(add), '')
  if (confirm.length) out.push('Please confirm the user has these (they could not be verified, or the value is decided at run time):', ...groupLines(confirm), '')
  return out.join('\n').trimEnd() + '\n'
}
async function copyRequest(sys: SysBlock, items: { workflow: string; rows: Row[] }[]) {
  try { await navigator.clipboard.writeText(requestFor(sys, items)); toast('Request copied. Paste it into your ticket for the security team.') } catch (e) { toast(e) }
}
async function copyAll() {
  try {
    const out = systems.value.filter(s => s.workflows.some(w => needsAction(w.rows)))
      .map(s => requestFor(s, s.workflows.filter(w => needsAction(w.rows)))).join('\n')
    await navigator.clipboard.writeText(out); toast('Combined request for every system copied.')
  } catch (e) { toast(e) }
}
const anyPending = computed(() => systems.value.some(s => s.workflows.some(w => needsAction(w.rows))))
</script>
<template>
  <section class="page">
    <div class="head"><div><h1>Authorizations</h1><p>Every authorization value each workflow needs, per system, compared with that system's RFC user when its health check last ran.</p></div>
      <div style="display:flex;gap:8px"><button class="btn sm" :disabled="refreshing" @click="refresh"><span v-if="refreshing" class="spinner" />Refresh</button>
      <button v-if="anyPending" class="btn primary sm" @click="copyAll">Copy request for every system</button></div></div>
    <p v-if="loading" class="muted">Loading…</p>
    <p v-else-if="!systems.length" class="muted">No system has a workflow set up with authorization data yet. Run a health check on a workflow's setup page first.</p>
    <template v-for="sys in systems" :key="sys.system_id">
      <div class="head" style="margin-top:20px"><h2 style="margin:0">{{ sys.label }} <span class="muted mono" style="font-weight:400">({{ sys.sid }})</span></h2></div>
      <div v-for="wf in sys.workflows" :key="wf.workflow" class="panel" style="margin-bottom:12px">
        <div class="in" style="padding:14px 16px;display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap">
          <div>
            <h3 class="mono" style="margin:0"><router-link :to="`/admin/workflows/${wf.workflow}/${sys.system_id}`">{{ wf.workflow }}</router-link></h3>
            <p class="authsum"><b>{{ count(wf.rows, 'missing') }}</b> missing · <b>{{ count(wf.rows, 'unknown') + count(wf.rows, 'review') }}</b> to review · <b>{{ count(wf.rows, 'granted') }}</b> granted</p>
          </div>
          <button v-if="needsAction(wf.rows)" class="btn sm" @click="copyRequest(sys, [wf])">Copy request for security</button>
        </div>
        <div class="tablewrap"><table><thead><tr><th>Object</th><th>Field</th><th>Value</th><th>Status</th></tr></thead><tbody>
          <tr v-for="(r, i) in sorted(wf.rows)" :key="i">
            <td class="mono">{{ r.object }}</td><td class="mono">{{ r.field }}</td>
            <td><span class="mono">{{ r.value }}</span><span v-if="isPriority(r)" class="help block"><b>Request this first</b> · needed to check every other authorization</span><span v-else-if="r.source" class="help block">Needed by {{ r.source }}<template v-if="r.note"> · {{ r.note }}</template></span></td>
            <td><StatusPill :status="r.status" :label="STATUS_LABEL[r.status]" /></td>
          </tr>
        </tbody></table></div>
      </div>
    </template>
  </section>
</template>
