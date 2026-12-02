<script setup lang="ts">
import { toast } from '../toast'

const props = defineProps<{ label: string; text: string; filename: string; pasteInto?: string; fill?: boolean }>()

function copyFromTextArea() {
  // Clipboard API access is unavailable on plain HTTP outside localhost.
  const focused = document.activeElement
  const field = document.createElement('textarea')
  field.value = props.text
  field.readOnly = true
  field.style.position = 'fixed'
  field.style.opacity = '0'
  document.body.append(field)
  try {
    field.select()
    return document.execCommand('copy')
  } finally {
    field.remove()
    if (focused instanceof HTMLElement) focused.focus({ preventScroll: true })
  }
}

async function copySource() {
  try {
    if (navigator.clipboard?.writeText) {
      await navigator.clipboard.writeText(props.text)
    } else if (!copyFromTextArea()) {
      throw new Error('Clipboard unavailable')
    }
    toast('ABAP source copied')
  } catch {
    toast('Could not copy ABAP source. Select the text to copy it manually.')
  }
}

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
        <button type="button" class="btn sm" @click="copySource">Copy text</button>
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
