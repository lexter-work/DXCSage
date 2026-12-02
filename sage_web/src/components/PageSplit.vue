<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref, useId, watch } from 'vue'
import Icon from './Icon.vue'

const MIN_WIDTH = 220
const MAX_WIDTH = 420
const DETAIL_MIN = 330
const props = defineProps<{ label: string; sidebarLabel: string; available: boolean }>()
const expanded = defineModel<boolean>('expanded', { default: true })
const preferredWidth = defineModel<number>('width', { default: 280 })
const sidebarId = useId()
const frame = ref<HTMLElement>()
const frameWidth = ref(MAX_WIDTH + DETAIL_MIN)
const dragging = ref<{ pointerId: number; startX: number; startWidth: number }>()
const shown = computed(() => props.available && expanded.value)
const maxWidth = computed(() => Math.max(MIN_WIDTH, Math.min(MAX_WIDTH, frameWidth.value - DETAIL_MIN)))
const width = computed(() => Math.min(maxWidth.value, Math.max(MIN_WIDTH, preferredWidth.value)))
let observer: ResizeObserver | undefined

onMounted(() => {
  if (!frame.value) return
  observer = new ResizeObserver(([entry]) => { frameWidth.value = Math.floor(entry.contentRect.width) })
  observer.observe(frame.value)
})
onUnmounted(() => observer?.disconnect())
watch(shown, open => { if (!open) dragging.value = undefined })

function resize(next: number) {
  preferredWidth.value = Math.min(maxWidth.value, Math.max(MIN_WIDTH, Math.round(next)))
}

function startDrag(event: PointerEvent) {
  if (!event.isPrimary || event.button !== 0) return
  const handle = event.currentTarget as HTMLElement
  handle.focus({ preventScroll: true })
  handle.setPointerCapture(event.pointerId)
  dragging.value = { pointerId: event.pointerId, startX: event.clientX, startWidth: width.value }
  event.preventDefault()
}

function moveDrag(event: PointerEvent) {
  const drag = dragging.value
  if (drag?.pointerId === event.pointerId) resize(drag.startWidth + event.clientX - drag.startX)
}

function resizeByKey(event: KeyboardEvent) {
  const widths = { ArrowLeft: width.value - 10, ArrowRight: width.value + 10, Home: MIN_WIDTH, End: maxWidth.value }
  if (!Object.hasOwn(widths, event.key)) return
  resize(widths[event.key as keyof typeof widths])
  event.preventDefault()
}
</script>

<template>
  <div class="page-split">
    <div class="toolbar">
      <div class="search">
        <button type="button" class="btn sidebar-toggle" :disabled="!available" :aria-controls="sidebarId"
                :aria-expanded="shown" @click="expanded = !expanded">
          <Icon :name="shown ? 'collapse' : 'expand'" />
          {{ shown ? 'Hide' : 'Show' }} {{ sidebarLabel }}
        </button>
        <slot name="search" />
      </div>
      <div v-if="$slots.filters" class="filters"><slot name="filters" /></div>
      <div v-if="$slots.actions || $slots.summary" class="toolbar-end">
        <slot name="summary" />
        <slot name="actions" />
      </div>
    </div>
    <slot name="before" />
    <section ref="frame" class="frame" :class="{ panel: available, split: shown }" :aria-label="label"
             :style="{ '--sidebar-width': width + 'px', '--detail-min': DETAIL_MIN + 'px' }">
      <div v-show="shown" :id="sidebarId" class="sidebar"><slot name="sidebar" /></div>
      <div v-if="shown" class="divider" :class="{ dragging }" role="separator" tabindex="0"
           :aria-label="`Resize ${sidebarLabel}`" aria-orientation="vertical" :aria-controls="sidebarId"
           :aria-valuemin="MIN_WIDTH" :aria-valuemax="maxWidth" :aria-valuenow="width" :aria-valuetext="`${width} pixels`"
           title="Drag to resize or use the arrow keys"
           @pointerdown="startDrag" @pointermove="moveDrag" @pointercancel="dragging = undefined"
           @lostpointercapture="dragging = undefined" @keydown="resizeByKey" />
      <div class="content"><slot /></div>
    </section>
  </div>
</template>

<style scoped>
.page-split { container-type:inline-size; min-width:0 }
.toolbar,.search,.filters,.toolbar-end { display:flex; align-items:center; gap:8px }
.toolbar,.filters,.toolbar-end { flex-wrap:wrap }
.toolbar { margin-bottom:16px }
.search { flex:1 1 285px; max-width:460px; min-width:0 }
.search :slotted(input) { flex:1; width:100% }
.sidebar-toggle { flex:none }
.toolbar-end { margin-inline-start:auto; min-width:0 }
.frame { position:relative; display:grid; grid-template-columns:minmax(0,1fr); align-items:start }
.frame.split { grid-template-columns:min(var(--sidebar-width), calc(100% - var(--detail-min))) minmax(0,1fr) }
.sidebar { min-width:0; min-height:100%; border-inline-end:1px solid var(--line); border-radius:6px 0 0 6px; background:var(--sunken) }
.content { min-width:0 }
.divider {
  position:absolute; z-index:1; top:0; bottom:0;
  left:min(var(--sidebar-width), calc(100% - var(--detail-min)));
  width:14px; transform:translateX(-50%); cursor:col-resize; touch-action:none;
}
.divider::after {
  content:""; position:absolute; top:28px; left:50%; width:4px; height:28px;
  transform:translateX(-50%); border-radius:3px; background:var(--line-2);
}
.divider:is(:hover,:focus-visible,.dragging)::after { background:var(--accent) }
@container (max-width:650px) {
  .frame.split { grid-template-columns:minmax(0,1fr) }
  .sidebar { max-height:230px; overflow:auto; border-inline-end:0; border-bottom:1px solid var(--line); border-radius:6px 6px 0 0 }
  .divider { display:none }
}
@container (max-width:480px) {
  .search { flex-basis:100%; max-width:none }
  .sidebar-toggle { padding-inline:8px }
  .filters { max-width:100% }
}
</style>
