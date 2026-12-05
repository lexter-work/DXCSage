<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { get } from '../api'
import { copyText } from '../clipboard'
import { filterRows, toTsv, type ResultTable, type ResultView } from '../results'

const SHOWN = 25
const props = defineProps<{ callId: number }>()
const view = ref<ResultView | null>(null), error = ref('')
const query = ref<Record<string, string>>({}), all = ref<Record<string, boolean>>({})
const rowsOf = (t: ResultTable) => filterRows(t.rows, query.value[t.name] ?? '')
const toneOf = (t: ResultTable, row: ResultTable['rows'][number], column: number) => t.tones[column]?.[t.rows.indexOf(row)] ?? ''
onMounted(async () => {
  try { view.value = await get<ResultView>(`api/tool-calls/${props.callId}/view`) } catch (e) { error.value = (e as Error).message }
})
</script>
<template>
  <p v-if="error" class="help bad result">The result tables could not be loaded: {{ error }}</p>
  <section v-else-if="view && (view.tables.length || view.facts.length)" class="result" aria-label="Result">
    <dl v-if="view.facts.length" class="facts">
      <div v-for="f in view.facts" :key="f.label" :class="f.tone"><dt>{{ f.label }}</dt><dd>{{ f.value }}</dd></div>
    </dl>
    <div v-for="n in view.notes" :key="n.title" class="notes"><b>{{ n.title }}</b><ul><li v-for="(x, i) in n.items" :key="i">{{ x }}</li></ul></div>
    <details v-for="(t, k) in view.tables" :key="t.name" :open="k === 0">
      <summary>{{ t.name }} <span class="help">{{ t.rows.length }} row{{ t.rows.length === 1 ? '' : 's' }}</span></summary>
      <div class="tools">
        <input v-if="t.rows.length > 5" v-model="query[t.name]" type="search" :aria-label="`Filter ${t.name}`" placeholder="Filter" />
        <button type="button" class="btn sm" @click="copyText(toTsv(t.headers, rowsOf(t)), t.name)">Copy table</button>
      </div>
      <div class="scroll"><table>
        <thead><tr><th v-for="h in t.headers" :key="h" scope="col">{{ h }}</th></tr></thead>
        <tbody>
          <tr v-for="(row, i) in all[t.name] ? rowsOf(t) : rowsOf(t).slice(0, SHOWN)" :key="i">
            <td v-for="(cell, j) in row" :key="j" :class="toneOf(t, row, j)">{{ cell }}</td></tr>
          <tr v-if="!rowsOf(t).length"><td :colspan="t.headers.length" class="muted">No row matches the filter.</td></tr>
        </tbody>
      </table></div>
      <button v-if="rowsOf(t).length > SHOWN" type="button" class="btn sm" :aria-expanded="!!all[t.name]" @click="all[t.name] = !all[t.name]">
        {{ all[t.name] ? `Show first ${SHOWN}` : `Show all ${rowsOf(t).length}` }}</button>
    </details>
    <details v-for="x in view.texts" :key="x.name">
      <summary>{{ x.title }}</summary>
      <div class="tools"><button type="button" class="btn sm" @click="copyText(x.text, x.title)">Copy text</button></div>
      <pre>{{ x.text }}</pre>
    </details>
  </section>
</template>
<style scoped>
.result { display:grid; gap:12px; padding:12px 16px; border-top:1px solid var(--line); min-width:0 }
.facts { display:flex; flex-wrap:wrap; gap:8px; margin:0 }
.facts div { border:1px solid var(--line); border-radius:3px; padding:6px 12px; max-width:100% }
.facts dt { font-size:12px; color:var(--ink-2) }
.facts dd { margin:0; font-weight:600; overflow-wrap:anywhere }
.notes ul { margin:4px 0 0; padding-left:18px }
summary { cursor:pointer; font-weight:600 }
.tools { display:flex; gap:8px; flex-wrap:wrap; justify-content:flex-end; margin:8px 0 }
.tools input { margin-right:auto; max-width:260px }
.scroll { overflow:auto; max-height:420px; border:1px solid var(--line); margin-bottom:8px }
table { border-collapse:collapse; width:100%; font-size:12.5px }
th, td { text-align:left; vertical-align:top; padding:6px 10px; border-bottom:1px solid var(--line) }
th { position:sticky; top:0; background:var(--panel); white-space:nowrap }
td.good, td.warn, td.bad { font-weight:600 }
td.good { color:var(--ok) }
.facts .good { border-left:3px solid var(--ok) }
.facts .bad { border-left:3px solid var(--red) }
.facts .warn { border-left:3px solid var(--gold) }
td.bad { color:var(--red) }
td.warn { background:var(--warn-soft) }
pre { overflow:auto; max-height:360px; font-size:12px }
</style>
