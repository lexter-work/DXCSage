<script lang="ts">
export type AgentDraft = { id: number | null; name: string; provider: string; model: string; instructions: string; max_tokens: number | null | '' }
</script>
<script setup lang="ts">
import { computed } from 'vue'

const props = defineProps<{ modelValue: AgentDraft; models: Record<string, string[]> }>()
const names: Record<string, string> = { anthropic: 'Claude', openai: 'GPT', bedrock: 'Claude (Bedrock)' }
const listed = computed(() => props.models[props.modelValue.provider] ?? [])
const stale = computed(() => !!props.modelValue.model && !listed.value.includes(props.modelValue.model))
</script>
<template>
  <label class="lbl">Name<input v-model="modelValue.name" class="field" maxlength="60"></label>
  <label class="lbl">Provider<select v-model="modelValue.provider" class="field" @change="modelValue.model = ''">
    <option v-for="(_, p) in models" :key="p" :value="p">{{ names[p] ?? p }}</option></select></label>
  <label class="lbl">Model<select v-model="modelValue.model" class="field">
    <option value="" disabled>Choose a model</option>
    <option v-if="stale" :value="modelValue.model">{{ modelValue.model }}</option>
    <option v-for="m in listed" :key="m" :value="m">{{ m }}</option></select></label>
  <p v-if="stale" class="help bad" role="alert">{{ modelValue.model }} is no longer in the model list. Choose another model.</p>
  <label class="lbl">Instructions<textarea v-model="modelValue.instructions" class="field" rows="8" maxlength="8000"
 /></label>
  <label class="lbl">Max tokens (optional, 256 to 32000)<input v-model.number="modelValue.max_tokens" class="field mono" type="number" min="256" max="32000"></label>
</template>
