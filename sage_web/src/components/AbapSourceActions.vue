<script setup lang="ts">
import { toast } from '../toast'

const props = defineProps<{ text: string; filename: string }>()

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
  <div class="source-actions">
    <button type="button" class="btn sm" @click="copySource">Copy text</button>
    <button type="button" class="btn sm" @click="downloadSource">Download</button>
  </div>
</template>

<style scoped>
.source-actions { display:flex; flex-wrap:wrap; gap:8px }
</style>
