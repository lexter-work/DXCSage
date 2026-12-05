<script setup lang="ts">
import { copyText } from '../clipboard'
import type { Analysis } from '../messages'

defineProps<{ analysis: Analysis }>()
const when = (iso: string) => new Date(iso).toLocaleString([], { day: '2-digit', month: 'short', hour: '2-digit', minute: '2-digit', hour12: false })
</script>
<template>
  <section class="analysis" aria-label="Agent analysis">
    <header><b>Agent analysis</b><span class="help">{{ analysis.agent }} · {{ analysis.model }}</span></header>
    <p v-if="analysis.status === 'running'" class="muted" role="status">Analyzing…</p>
    <p v-else-if="analysis.status === 'failed'" class="help bad">{{ analysis.error ? `Analysis failed: ${analysis.error}` : 'Analysis failed' }}</p>
    <p v-else-if="analysis.status === 'interrupted'" class="help bad">Analysis interrupted. {{ analysis.error }}</p>
    <template v-else>
      <p v-if="analysis.status === 'unchanged'" class="help">{{ analysis.since ? `Unchanged since ${when(analysis.since)}` : 'Unchanged' }}</p>
      <p v-else class="help">Done</p>
      <div class="text">{{ analysis.text }}</div>
      <p class="help">AI-generated. Verify before you act on it.</p>
      <button type="button" class="btn sm copy" @click="copyText(analysis.text, 'Analysis')">Copy analysis</button>
    </template>
  </section>
</template>
<style scoped>
.analysis { display:grid; gap:6px; padding:10px 16px; border-top:1px solid var(--line) }
header { display:flex; flex-wrap:wrap; gap:8px; align-items:baseline }
p { margin:0 }
.copy { justify-self:start }
.text { white-space:pre-wrap; overflow-wrap:anywhere }
</style>
