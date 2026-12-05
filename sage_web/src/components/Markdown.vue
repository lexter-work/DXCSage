<script setup lang="ts">
import { computed } from 'vue'
import { markdown } from '../markdown'

const props = defineProps<{ text: string }>()
const html = computed(() => markdown(props.text))
</script>
<template><div class="md" v-html="html" /></template>
