<script setup lang="ts">
import { onBeforeUnmount, ref, watch } from 'vue'

const props = defineProps<{ phrases: string[] }>()
const at = ref(0)
let timer: ReturnType<typeof setInterval> | undefined
watch(() => props.phrases, () => {
  at.value = 0
  clearInterval(timer)
  if (typeof window !== 'undefined') timer = setInterval(() => { at.value = (at.value + 1) % props.phrases.length }, 3000)
}, { immediate: true })
onBeforeUnmount(() => clearInterval(timer))
</script>

<template>
  <!-- a screen reader hears one steady sentence, not every change -->
  <div class="thinking" role="status">
    <span class="spinner" aria-hidden="true" /><span aria-hidden="true">{{ phrases[at] }}</span><span class="sr">Sage is working</span>
  </div>
</template>
