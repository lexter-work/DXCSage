<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { get } from '../../api'
import StatusPill from '../../components/StatusPill.vue'
import { toast } from '../../toast'

const ORDER: Record<string, number> = { missing: 0, unknown: 1, review: 2, granted: 3 }
const STATUS_LABEL: Record<string, string> = { granted: 'Granted', missing: 'Missing', review: 'To review', unknown: 'Unknown' }

type Row = { object: string; field: string; value: string; status: string; source?: string; note?: string }
type WfBlock = { workflow: string; rows: Row[] }
type SysBlock = { system_id: number; label: string; sid: string; workflows: WfBlock[] }

const loading = ref(true)
const systems = ref<SysBlock[]>([])

onMounted(async () => {
  try {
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
      if (!sys) bySystem.set(b.system_id, sys = { system_id: b.system_id, label: b.label, sid: b.sid, workflows: [] })
      sys.workflows.push({ workflow: wf.name, rows })
    })
    systems.value = [...bySystem.values()].sort((a, b) => a.label.localeCompare(b.label))
  } catch (e) { toast(e) } finally { loading.value = false }
})

const isPriority = (r: Row) => r.field === 'RFC_NAME' && r.value === 'SUSR_USER_AUTH_FOR_OBJ_GET'
const sorted = (rows: Row[]) => [...rows].sort((a, b) => Number(isPriority(b)) - Number(isPriority(a)) || ORDER[a.status] - ORDER[b.status] || a.object.localeCompare(b.object) || a.field.localeCompare(b.field))
const count = (rows: Row[], s: string) => rows.filter(r => r.status === s).length
</script>
<template>
  <section class="page">
    <div class="head"><div><h1>Authorizations</h1><p>Every authorization value each workflow needs, per system, compared with that system's RFC user when its health check last ran.</p></div></div>
    <p v-if="loading" class="muted">Loading…</p>
    <p v-else-if="!systems.length" class="muted">No system has a workflow set up with authorization data yet. Run a health check on a workflow's setup page first.</p>
    <template v-for="sys in systems" :key="sys.system_id">
      <div class="head" style="margin-top:20px"><h2 style="margin:0">{{ sys.label }} <span class="muted mono" style="font-weight:400">({{ sys.sid }})</span></h2></div>
      <div v-for="wf in sys.workflows" :key="wf.workflow" class="panel" style="margin-bottom:12px">
        <div class="in">
          <h3 class="mono" style="margin:0"><router-link :to="`/admin/workflows/${wf.workflow}/${sys.system_id}`">{{ wf.workflow }}</router-link></h3>
          <p class="authsum"><b>{{ count(wf.rows, 'missing') }}</b> missing · <b>{{ count(wf.rows, 'unknown') + count(wf.rows, 'review') }}</b> to review · <b>{{ count(wf.rows, 'granted') }}</b> granted</p>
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
