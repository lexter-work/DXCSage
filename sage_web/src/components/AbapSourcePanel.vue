<script setup lang="ts">
import { copyText } from '../clipboard'

const props = defineProps<{ label: string; text: string; filename: string; pasteInto?: string; fill?: boolean }>()

function downloadSource() {
  const url = URL.createObjectURL(new Blob([props.text], { type: 'text/plain;charset=utf-8' }))
  const link = document.createElement('a')
  link.href = url
  link.download = props.filename.replace(/[^A-Za-z0-9_.-]/g, '-')
  document.body.append(link)
  try {
    link.click()
  } finally {
    link.remove()
    window.setTimeout(() => URL.revokeObjectURL(url), 1000)
  }
}
</script>

<template>
  <div class="source-panel" :class="{ fill }">
    <div class="source-header">
      <h3 class="source-heading">{{ label }}</h3>
      <div class="source-actions">
        <button type="button" class="btn sm" @click="copyText(text, 'ABAP source')">Copy text</button>
        <button type="button" class="btn sm" @click="downloadSource">Download</button>
      </div>
    </div>
    <p v-if="pasteInto" class="help source-target">Paste into: {{ pasteInto }}</p>
    <pre tabindex="0" :aria-label="label">{{ text }}</pre>
  </div>
</template>

<style scoped>
.source-panel { min-width:0 }
.source-panel + .source-panel { margin-top:16px }
.source-header { display:flex; flex-wrap:wrap; justify-content:space-between; align-items:center; gap:8px }
h3.source-heading { margin:0; font-size:14px; font-weight:650 }
.source-actions { display:flex; flex-wrap:wrap; gap:8px }
.source-target { margin:5px 0 6px }
.source-panel pre { margin:0; max-height:480px }
.source-header + pre { margin-top:6px }
.source-panel.fill { display:flex; flex:1; flex-direction:column; min-height:0 }
.source-panel.fill pre { flex:1; min-height:0; max-height:none; font-size:14px }
</style>
