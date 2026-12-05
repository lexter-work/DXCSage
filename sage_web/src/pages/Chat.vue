<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { del, get, post } from '../api'
import { BUILTIN_COMMANDS, parseCommand, suggest, type Command, type CommandSuggestion, type LookupResult } from '../commands'
import { applyEvent, buildItems, stackSteps, type Item, type Msg, type RunDetail, type ToolItem } from '../messages'
import { layout, toggleThreads, setThreadsCollapsed } from '../layout'
import AnalysisBlock from '../components/AnalysisBlock.vue'
import ConfirmModal from '../components/ConfirmModal.vue'
import StatusPill from '../components/StatusPill.vue'
import Icon from '../components/Icon.vue'
import { toast } from '../toast'
import { commandText, planRetry } from '../retry'
import { session } from '../session'
import { starters, type Starter } from '../starters'
import { thinkingPhrases } from '../thinking'
import ThinkingLine from '../components/ThinkingLine.vue'
import ResultTables from '../components/ResultTables.vue'
import Markdown from '../components/Markdown.vue'
import { copyText } from '../clipboard'

const PROVIDER_NAMES: Record<string, string> = { anthropic: 'Claude', openai: 'GPT', bedrock: 'Claude (Bedrock)' }
const pname = (p: string) => PROVIDER_NAMES[p] ?? p

const chats = ref<any[]>([]), current = ref<any | null>(null), items = ref<Item[]>([])
const chatModel = ref<{ provider: string; model: string | null; ready: boolean } | null>(null)
const text = ref(''), activeRun = ref<number | null>(null), resumeAt = ref<string | null>(null)
const commands = ref<Command[]>(BUILTIN_COMMANDS), messageInput = ref<HTMLTextAreaElement | null>(null), sending = ref(false)
const commandIndex = ref(0), suggestionsDismissed = ref(false)
// declared here: the watchers below run during setup and read the attached files
const pending = ref<any[]>([])
const attached = computed(() => pending.value.filter(f => f.chatId === current.value?.id))
const caret = ref(0), sap = ref<LookupResult | null>(null)
const trackCaret = () => { caret.value = messageInput.value?.selectionStart ?? text.value.length }
const offer = computed(() => suggest(text.value.slice(0, caret.value), commands.value,
  { tail: text.value.slice(caret.value), files: attached.value, sap: sap.value }))
const hidden = computed(() => sending.value || suggestionsDismissed.value)
const suggestions = computed(() => hidden.value ? [] : offer.value.items)
const note = computed(() => hidden.value ? '' : offer.value.note)
watch(text, () => { suggestionsDismissed.value = false }, { flush: 'sync' })
watch(() => suggestions.value.map(s => s.text).join('\n'), () => { commandIndex.value = suggestions.value[0]?.optional ? -1 : 0 }, { flush: 'sync' })
let lookupTimer: number | undefined
watch(() => JSON.stringify(hidden.value ? null : offer.value.request), key => {
  clearTimeout(lookupTimer)
  if (key === 'null' || sap.value?.key === key) return
  lookupTimer = window.setTimeout(async () => {
    const { command, ...body } = JSON.parse(key)
    try {
      sap.value = { key, ...await post<Omit<LookupResult, 'key'>>(`api/commands/${command}/lookup`, body) }
    } catch (e) { sap.value = { key, options: [], error: e instanceof Error ? e.message : String(e) } }
  }, 400)
})
const showEarlier = ref(false)
const boundary = computed(() => {
  for (let i = items.value.length - 1; i >= 0; i--) {
    const item = items.value[i]
    if (item.kind === 'context') return { index: i, id: item.id }
  }
  return null
})
watch(() => boundary.value?.id, () => { showEarlier.value = false })
const visibleItems = computed(() => showEarlier.value || !boundary.value ? items.value : items.value.slice(boundary.value.index))
const confirmDel = ref<any | null>(null), runInfo = ref<Record<number, RunDetail>>({})
const runInfoRequests = new Map<number, symbol>()
const thopen = ref(false), listEl = ref<HTMLElement | null>(null), openBtn = ref<HTMLElement | null>(null)
const now = ref(Date.now())
let es: EventSource | null = null, lastEvent = 0, retry: number | undefined, tick: number | undefined, messages: Msg[] = []

const small = window.matchMedia('(max-width:1000px)')
const tz = Intl.DateTimeFormat().resolvedOptions().timeZone
const hm = (iso?: string | null, sec = false) => iso ? new Date(iso).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', ...(sec ? { second: '2-digit' } : {}), hour12: false }) : '—'
const dur = (a?: string | null, b?: string | null) => {
  if (!a) return '—'
  const s = Math.max(0, Math.round(((b ? Date.parse(b) : now.value) - Date.parse(a)) / 1000))
  return s >= 3600 ? `${Math.floor(s / 3600)}h ${Math.floor(s % 3600 / 60)}m` : s >= 60 ? `${Math.floor(s / 60)}m ${s % 60}s` : `${s}s`
}
const stepMs = (ms?: number) => ms == null ? '' : ms < 60000 ? `${(ms / 1000).toFixed(1)}s` : `${Math.round(ms / 60000)}m`
const k = (n: number) => n >= 1000 ? `${(n / 1000).toFixed(1)}k` : String(n)
const tokens = (it: ToolItem) => { const r = it.runId != null ? runInfo.value[it.runId]?.run : null; return r ? `${k(r.tokens_in)} / ${k(r.tokens_out)}` : '—' }
const analysisOf = (it: ToolItem) => it.runId != null
  ? runInfo.value[it.runId]?.tool_calls.find(c => c.id === it.callId)?.analysis
  : null

const stepClass = (s: string) => ({ done: s === 'ok', wait: s === 'waiting', run: s === 'running', err: s === 'error' })
const dotOf = (s?: string) => s === 'waiting' || s === 'running' ? 'warn' : s === 'done' ? 'ok' : s === 'failed' ? 'bad' : 'off'
const subOf = (c: any) => `${{ waiting: 'Waiting for a workflow', running: 'Running', done: 'Done', failed: 'Failed', cancelled: 'Cancelled' }[c.last_run_status as string] ?? 'No messages yet'}`
const groups = computed(() => {
  const day = (c: any) => Math.floor((Date.now() - Date.parse(c.created_at)) / 86400000)
  const g = [['Today', chats.value.filter(c => day(c) < 1)], ['This week', chats.value.filter(c => day(c) >= 1 && day(c) < 7)], ['Earlier', chats.value.filter(c => day(c) >= 7)]] as const
  return g.filter(([, l]) => l.length)
})

const commandsLoaded = ref(false)
const loadCommands = () => get('api/commands').then(list => { commands.value = [...BUILTIN_COMMANDS, ...list]; commandsLoaded.value = true }).catch(toast)
async function loadChats() {
  const [list, active] = await Promise.all([get('api/chats'), get('api/chat-model')])
  chats.value = list; chatModel.value = active
  const open = chats.value.find(c => c.id === current.value?.id)
  if (open) current.value = open                                     // its name may have changed
}
async function loadRunInfo(id: number) {
  const request = Symbol()
  runInfoRequests.set(id, request)
  try {
    const detail = await get<RunDetail>(`api/runs/${id}`)
    if (runInfoRequests.get(id) !== request) return
    runInfo.value[id] = detail
  } catch { return /* run info is a nicety */ }
  finally {
    if (runInfoRequests.get(id) === request) runInfoRequests.delete(id)
  }
  // Live cards come from events, which carry no system; match them to the stored calls in order.
  const calls = runInfo.value[id].tool_calls
  items.value.filter((i): i is ToolItem => i.kind === 'tool' && i.id.startsWith('live-') && i.runId === id)
    .forEach((it, n) => { const c = calls[n]; if (c) { it.callId = c.id; it.system = c.system; it.startedAt ??= c.started_at } })
}
function rebuild() { items.value = buildItems(messages, activeRun.value, runInfo.value) }
async function loadMessages() {
  if (!current.value) return
  messages = await get(`api/chats/${current.value.id}/messages`)
  const ids = [...new Set(messages.map(m => m.run_id).filter((x): x is number => x != null))]
  await Promise.all(ids.map(loadRunInfo))
  rebuild()
}
function closeStream() { es?.close(); es = null; clearTimeout(retry) }
function startTick() { clearInterval(tick); tick = window.setInterval(() => (now.value = Date.now()), 1000) }

function attach(runId: number, after = 0) {
  closeStream()
  activeRun.value = runId; lastEvent = after
  if (after === 0) { rebuild(); toBottom() }
  loadRunInfo(runId)
  es = new EventSource(`api/runs/${runId}/events?after=${lastEvent}`)
  es.onmessage = async (e) => {
    lastEvent = Number(e.lastEventId) || lastEvent
    const ev = JSON.parse(e.data)
    if (ev.type === 'waiting') resumeAt.value = ev.data.resume_at
    if (ev.type === 'tool_end') resumeAt.value = null
    if (['done', 'error', 'cancelled'].includes(ev.type)) {
      closeStream(); activeRun.value = null; resumeAt.value = null
      if (ev.type === 'error') toast(ev.data.error || 'The run failed.')
      if (current.value) await follow(current.value.id)
      return
    }
    applyEvent(items.value, ev)
    for (const it of items.value) if (it.kind === 'tool' && it.runId == null) it.runId = runId
    if (['tool_start', 'tool_end', 'waiting', 'analysis'].includes(ev.type)
        || (ev.type === 'tool_step' && ev.data.task === 'agent_analyze' && ev.data.status === 'running')) loadRunInfo(runId)
  }
  // EventSource reconnects with Last-Event-ID, not our ?after=, so reopen by hand.
  es.onerror = () => { if (activeRun.value === runId) { es?.close(); retry = window.setTimeout(() => attach(runId, lastEvent), 1000) } }
}

async function select(c: any) {
  closeStream(); activeRun.value = null; resumeAt.value = null; current.value = c
  queue.value = emptyQueue(); stick = true
  await Promise.all([loadMessages(), loadQueue(c.id)])
  if (['running', 'waiting'].includes(c.last_run_status)) attach(c.last_run_id)
  if (small.matches) thopen.value = false
}
// A new chat exists only in the page until something is sent. The list shows a chat once it has a message.
function newChat() {
  closeStream(); activeRun.value = null; resumeAt.value = null
  current.value = { id: null, title: 'New chat' }
  messages = []; items.value = []; queue.value = emptyQueue(); stick = true
  setThreadsCollapsed(false)
  if (small.matches) thopen.value = false
  nextTick(() => messageInput.value?.focus())
}
/** The id of the open chat, created on the server first if it is still new. */
function ensureChat(): Promise<number> {
  const chat = current.value
  if (chat.id != null) return Promise.resolve(chat.id)
  chat.creating ??= post('api/chats', {}).then(r => (chat.id = r.id)).catch(e => { chat.creating = null; throw e })
  return chat.creating
}
// Excel change requests: attach a file (or just describe the changes in the message), and download a template.
const fileInput = ref<HTMLInputElement | null>(null), uploading = ref(false)
const templates = [['user_roles', 'User roles (assign or unassign)'], ['role_auth', 'Role authorizations'], ['tcode_removal', 'Remove transaction codes']]
async function onFiles(e: Event) {
  const input = e.target as HTMLInputElement
  if (!current.value || !input.files?.length) return
  uploading.value = true
  try {
    const chatId = await ensureChat()                           // an upload belongs to a chat
    for (const f of Array.from(input.files)) {
      const r = await fetch(`api/chats/${chatId}/uploads?filename=${encodeURIComponent(f.name)}`, { method: 'PUT', credentials: 'same-origin', body: f })
      const j = await r.json().catch(() => ({}))
      if (!r.ok) { toast(j.detail ?? 'The upload failed.'); continue }
      pending.value.push({ ...j, chatId })
    }
  } catch (e) { toast(e) } finally { uploading.value = false; input.value = '' }
}
const summary = (f: any) => (f.kind ? `${f.kind_title}: ${f.rows} row(s)` + (f.error_count ? `, ${f.error_count} row error(s)` : '') : 'layout not recognised')
// Starts a run in the open chat and follows it. `build` may throw: its message is shown.
async function start(chatId: number, build: () => [path: string, body: unknown], accepted: () => void) {
  sending.value = true
  const queueing = !!activeRun.value
  try {
    const [path, body] = build()
    const { run_id } = await post(`api/chats/${chatId}/${queueing ? 'queue' : path}`, body)
    if (current.value?.id !== chatId) { await loadChats(); return }
    accepted()
    toBottom()
    if (!chats.value.some(c => c.id === chatId)) {              // first message: list the chat, then pick up the name the model gives it
      loadChats().catch(toast)
      for (const ms of [4000, 12000]) window.setTimeout(() => loadChats().catch(() => {}), ms)
    }
    if (!run_id) return await loadQueue(chatId)                  // queued: it starts after the active run
    if (queueing) await loadQueue(chatId)
    const updated = await get(`api/chats/${chatId}/messages`).catch(toast)
    if (current.value?.id !== chatId) return
    if (updated) messages = updated
    attach(run_id)
  } catch (e) { toast(e) } finally { sending.value = false }
}
async function send() {
  if (!current.value || !text.value.trim() || sending.value) return
  const draft = text.value
  const isCommand = draft.trimStart().startsWith('/')
  const files = [...attached.value]
  const build = (): [string, unknown] => {
    if (!isCommand) return ['runs', { text: draft, files: files.map(f => f.id) }]
    const command = parseCommand(draft, commands.value)
    if (files.length && !('file_id' in command.params) && !('changes' in command.params)
        && commands.value.find(c => c.name === command.workflow)?.input_fields.some(f => f.name === 'file_id')) {
      if (files.length !== 1) throw new Error('Attach one Excel file for this slash command.')
      command.params.file_id = files[0].id
    }
    // Keep the attachment selected so the same file can be used to confirm a reviewed change.
    return ['commands', command]
  }
  let chatId: number | null = current.value.id
  if (chatId == null) {
    sending.value = true
    try {
      build()                                                   // a command that cannot be read creates no chat
      chatId = await ensureChat()
    } catch (e) { sending.value = false; return toast(e) }
    if (current.value?.id !== chatId) { sending.value = false; return }
  }
  await start(chatId, build, () => {
    text.value = ''
    if (isCommand) loadCommands()
    else pending.value = pending.value.filter(f => !files.includes(f))
  })
}
// Requests that wait for the active run. The server keeps them and starts them.
interface Queued { id: number; kind: 'run' | 'command'; text?: string; workflow?: string; params?: Record<string, unknown> }
const emptyQueue = () => ({ paused: '', items: [] as Queued[] })
const queue = ref(emptyQueue()), interrupt = ref<{ chatId: number; id: number } | null>(null), queueBusy = ref(false)
const queuedText = (q: Queued) => q.kind === 'command' ? commandText(q.workflow!, q.params ?? {}) : q.text!
async function loadQueue(chatId: number) {
  const state = await get(`api/chats/${chatId}/queue`).catch(toast)
  if (state && current.value?.id === chatId) queue.value = state
}
// Reload the chat and, if the server started another run in it, follow that one.
async function follow(chatId: number) {
  await loadMessages(); await loadChats(); await loadQueue(chatId)
  const c = chats.value.find(x => x.id === chatId)
  if (current.value?.id !== chatId || !c || !['running', 'waiting'].includes(c.last_run_status) || c.last_run_id === activeRun.value) return
  await loadMessages()
  attach(c.last_run_id)
}
async function queueAction(chatId: number, action: () => Promise<any>) {
  queueBusy.value = true
  try {
    const result = await action()
    if (result?.run_id) await follow(chatId)
    else await loadQueue(chatId)
    return result
  } catch (e) { toast(e); await loadQueue(chatId) } finally { queueBusy.value = false }
}
async function runNow(chatId: number, id: number, confirmed = false) {
  toBottom()
  const result = await queueAction(chatId, () => post(`api/chats/${chatId}/queue/${id}/now`, { confirmed }))
  if (result?.needs_confirm) interrupt.value = { chatId, id }
}
function confirmedInterrupt() {
  const item = interrupt.value
  interrupt.value = null
  if (item && current.value?.id === item.chatId) runNow(item.chatId, item.id, true)
}
const unqueue = (chatId: number, id: number) => queueAction(chatId, () => del(`api/chats/${chatId}/queue/${id}`))
const resumeQueue = (chatId: number) => queueAction(chatId, () => post(`api/chats/${chatId}/queue/resume`, {}))

// The message list follows new output until the user scrolls up; sending, retrying and a new run jump to the end again.
const msgsEl = ref<HTMLElement | null>(null)
let stick = true
const scrollDown = () => { const el = msgsEl.value; if (el) el.scrollTop = el.scrollHeight }
function toBottom() { stick = true; nextTick(scrollDown) }
function onScroll() { const el = msgsEl.value; if (el) stick = el.scrollHeight - el.scrollTop - el.clientHeight < 80 }
watch([items, runInfo, activeRun], () => { if (stick) scrollDown() }, { deep: true, flush: 'post' })
// A chat nothing was sent in yet: greeting and starters, with the message box in the middle.
const fresh = computed(() => !!current.value && (current.value.id == null || !!current.value.creating) && !items.value.length)
const cards = computed(() => starters(commands.value))
const noWorkflow = computed(() => commandsLoaded.value && !commands.value.some(c => c.systems?.length))
async function useStarter(starter: Starter) {
  if (text.value.trim() && !cards.value.some(c => c.text === text.value)) return toast('Clear the message box first.')
  text.value = ''
  caret.value = 0
  await chooseCommand({ label: '', detail: '', text: starter.text })         // fills the box only: nothing runs until it is sent
}
const confirmRetry = ref<{ chatId: number; text: string } | null>(null)
const sendAgain = (chatId: number, again: string) => start(chatId, () => ['runs', { text: again, files: [] }], () => {})
async function retryItem(item: Item) {
  if (!current.value || activeRun.value || sending.value) return
  const chatId = current.value.id
  const plan = planRetry(item, items.value, commands.value)
  if (!plan) return
  if (plan.do === 'command') await start(chatId, () => ['commands', plan.command], loadCommands)
  else if (plan.do === 'text') await sendAgain(chatId, plan.text)
  else if (plan.do === 'draft') {
    if (text.value.trim()) return toast('Clear the message box first, then retry.')
    await chooseCommand({ label: '', detail: '', text: plan.text })
    suggestionsDismissed.value = true
    toast(plan.hint)
  } else confirmRetry.value = { chatId, text: plan.text }
}
function confirmedRetry() {
  const again = confirmRetry.value
  confirmRetry.value = null
  if (again && current.value?.id === again.chatId && !activeRun.value && !sending.value) sendAgain(again.chatId, again.text)
}
async function chooseCommand(suggestion: CommandSuggestion) {
  const at = suggestion.cursor ?? suggestion.text.length
  text.value = suggestion.text + text.value.slice(caret.value)
  caret.value = at
  await nextTick()
  const input = messageInput.value
  input?.focus()
  input?.setSelectionRange(at, at)
}
function onKey(e: KeyboardEvent) {
  if (e.isComposing) return
  const count = suggestions.value.length
  if (count) {
    if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
      e.preventDefault()
      const down = e.key === 'ArrowDown'
      commandIndex.value = commandIndex.value < 0 ? (down ? 0 : count - 1) : (commandIndex.value + (down ? 1 : count - 1)) % count
      document.getElementById(`command-option-${commandIndex.value}`)?.scrollIntoView({ block: 'nearest' })
      return
    }
    if ((e.key === 'Tab' || (e.key === 'Enter' && commandIndex.value >= 0)) && !e.shiftKey) {
      e.preventDefault()
      chooseCommand(suggestions.value[Math.max(commandIndex.value, 0)])
      return
    }
    if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); suggestionsDismissed.value = true; return }
  }
  if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); send() }
}
const cancelling = ref(false)
async function cancel() {
  if (!activeRun.value) return
  cancelling.value = true
  try { await post(`api/runs/${activeRun.value}/cancel`) } catch (e) { toast(e) } finally { cancelling.value = false }
}
async function remove() {
  const c = confirmDel.value; confirmDel.value = null
  await del(`api/chats/${c.id}`).catch(toast)
  if (current.value?.id === c.id) { current.value = null; items.value = []; closeStream(); activeRun.value = null }
  await loadChats()
}

watch(thopen, async (o) => {
  if (o) { await nextTick(); (listEl.value?.querySelector<HTMLElement>('.thread[aria-current="true"]') ?? listEl.value?.querySelector<HTMLElement>('.thclose'))?.focus() }
  else if (small.matches) openBtn.value?.focus()
})
const onEsc = (e: KeyboardEvent) => { if (e.key === 'Escape' && thopen.value) thopen.value = false }
const onSmall = () => { if (!small.matches) thopen.value = false }
const busy = computed(() => items.value.some(i => i.kind === 'tool' && (i.status === 'running' || i.status === 'waiting')))
watch(busy, (b) => { if (b) startTick(); else clearInterval(tick) })

onMounted(async () => {
  window.addEventListener('keydown', onEsc); small.addEventListener('change', onSmall)
  loadCommands()
  await loadChats()
  if (chats.value[0]) await select(chats.value[0])
})
onBeforeUnmount(() => { closeStream(); clearInterval(tick); window.removeEventListener('keydown', onEsc); small.removeEventListener('change', onSmall) })
</script>

<template>
  <section class="chat" :class="{ thc: layout.threadsCollapsed, thopen }">
    <div class="thscrim" @click="thopen = false" />
    <aside id="threads" ref="listEl" class="threads" :role="thopen ? 'dialog' : undefined" :aria-modal="thopen ? 'true' : undefined" aria-label="Chats">
      <div class="thbar">
        <span class="ttl">Chats</span>
        <button class="iconbtn thclose" aria-label="Close chat list" title="Close chat list" @click="thopen = false"><Icon name="close" /></button>
        <button class="iconbtn tg thtg" :aria-expanded="!layout.threadsCollapsed" aria-controls="threads"
                :title="layout.threadsCollapsed ? 'Expand chat list (Ctrl+Shift+B)' : 'Collapse chat list (Ctrl+Shift+B)'"
                :aria-label="layout.threadsCollapsed ? 'Expand chat list' : 'Collapse chat list'" @click="toggleThreads">
          <Icon :name="layout.threadsCollapsed ? 'expand' : 'collapse'" /></button>
      </div>
      <div class="rail">
        <button class="iconbtn newc" title="New chat" aria-label="New chat" @click="setThreadsCollapsed(false)"><Icon name="plus" /></button>
        <span class="sepr" />
        <button v-for="c in chats" :key="c.id" class="rt" :title="`${c.title} — ${subOf(c)}`" :aria-label="c.title"
                :aria-current="current?.id === c.id ? 'true' : undefined" @click="select(c)"><span class="dot" :class="dotOf(c.last_run_status)" /></button>
      </div>
      <div class="top">
        <button class="btn primary" :disabled="!chatModel?.ready" @click="newChat"><Icon name="plus" />New chat</button>
      </div>
      <div class="tlist">
        <template v-for="[label, list] in groups" :key="label">
          <div class="tgroup">{{ label }}</div>
          <div v-for="c in list" :key="c.id" class="trow">
            <button class="thread" :aria-current="current?.id === c.id ? 'true' : undefined" @click="select(c)">
              <b>{{ c.title }}</b><span class="dot" :class="dotOf(c.last_run_status)" /><small>{{ subOf(c) }}</small></button>
            <button class="iconbtn del" :aria-label="`Delete chat ${c.title}`" title="Delete chat" @click="confirmDel = c"><Icon name="trash" /></button>
          </div>
        </template>
        <p v-if="!chats.length" class="muted" style="padding:12px 8px;margin:0">No chats yet.</p>
      </div>
    </aside>

    <div class="conv" :class="{ fresh }">
      <div class="convhead" :class="{ 'no-thread': !current }">
        <button ref="openBtn" class="btn sm chatsbtn" aria-controls="threads" :aria-expanded="thopen" @click="thopen = true"><Icon name="chat" />Chats<span class="count">{{ chats.length }}</span></button>
        <h2 v-if="current">{{ current.title }}</h2>
        <template v-if="current">
          <span v-if="chatModel?.model" class="chip"><span class="k">Model</span> {{ pname(chatModel.provider) }} · <span class="mono">{{ chatModel.model }}</span></span>
          <span v-if="activeRun" class="chip"><span class="k">Run</span> <span class="mono">#{{ activeRun }}</span></span>
          <a v-if="current.id && items.length" class="btn sm download" :href="`api/chats/${current.id}/export.md`" download>Download chat</a>
        </template>
      </div>

      <div v-if="chatModel && !chatModel.ready" class="notice"><div class="callout"><span><b>The chat model is not available.</b> An admin must set the {{ pname(chatModel.provider) }} credentials, check the model list, or choose another chat model under Settings.</span></div></div>

      <div v-if="fresh" class="hero">
        <h2>What do you need to check, {{ session.user?.username }}?</h2>
        <p>Ask in plain words, or type <span class="mono">/</span> for commands.</p>
        <div v-if="cards.length" class="starters">
          <button v-for="s in cards" :key="s.title" type="button" class="starter" :disabled="!chatModel?.ready" @click="useStarter(s)">
            <b>{{ s.title }}</b><small class="mono">{{ s.text }}</small></button>
        </div>
        <p v-else-if="noWorkflow" class="help">No workflow is enabled on a system yet. An admin sets one up under Workflows.</p>
      </div>
      <div v-else-if="current" ref="msgsEl" class="msgs" @scroll.passive="onScroll">
        <button v-if="boundary && boundary.index > 0" type="button" class="btn sm context-toggle" :aria-expanded="showEarlier"
                @click="showEarlier = !showEarlier">{{ showEarlier ? 'Hide earlier messages' : 'Show earlier messages' }}</button>
        <template v-for="(it, i) in visibleItems" :key="i + (showEarlier ? 0 : boundary?.index ?? 0)">
          <div v-if="it.kind === 'user'" class="request"><div class="u">{{ it.text }}</div>
            <button type="button" class="btn sm ghost" :disabled="!!activeRun || sending" aria-label="Retry this request" @click="retryItem(it)">Retry</button></div>
          <div v-else-if="it.kind === 'assistant'" class="a"><div class="by"><span class="mk"><i /></span>Sage</div><Markdown :text="it.text" />
            <button type="button" class="btn sm" aria-label="Copy this response" @click="copyText(it.text, 'Response')">Copy</button></div>
          <div v-else-if="it.kind === 'ended'" class="callout ended" :class="{ failed: it.status === 'failed' }" role="status">
            <div><b>{{ it.status === 'failed' ? 'This request failed' : 'This request was stopped' }}</b><p v-if="it.reason">{{ it.reason }}</p></div>
          </div>
          <div v-else-if="it.kind === 'context'" class="callout context-notice">
            <div><b>{{ it.command === 'clear' ? 'Chat context cleared' : 'Chat context compacted' }}</b>
              <p v-if="it.summary">{{ it.summary }}</p></div>
          </div>
          <article v-else class="run" :class="{ 'command-run': it.command }" :aria-label="it.command ? 'Slash command run' : 'Workflow run'">
            <div class="runhead">
              <span class="name">{{ it.command ? `/${it.name}` : it.name }}</span>
              <span v-if="it.system || it.input?.system_name" class="on">on <b>{{ it.system?.label ?? it.input.system_name }}</b><template v-if="it.system"> · {{ it.system.sid }} · client {{ it.system.client }}</template></span>
              <span class="sp" />
              <span v-if="it.status === 'waiting'" class="pill warn"><span class="pulse">Waiting</span></span>
              <StatusPill v-else :status="it.status" :label="it.status === 'running' ? 'Running' : undefined" />
            </div>
            <div class="runmeta">
              <div><small>Started</small><b>{{ hm(it.startedAt ?? (it.runId != null ? runInfo[it.runId]?.run.started_at : undefined), true) }}</b></div>
              <div><small>Elapsed</small><b>{{ dur(it.startedAt ?? (it.runId != null ? runInfo[it.runId]?.run.started_at : undefined), it.status === 'running' || it.status === 'waiting' ? null : it.endedAt ?? (it.runId != null ? runInfo[it.runId]?.run.ended_at : null)) }}</b></div>
              <div><small>Steps</small><b>{{ it.steps.length }}</b></div>
              <div v-if="!it.command"><small>Tokens in / out</small><b>{{ tokens(it) }}</b></div>
            </div>
            <ol v-if="it.steps.length" class="steps">
              <li v-for="g in stackSteps(it.steps)" :key="g.seq" class="step" :class="stepClass(g.status)">
                <span class="mark"><Icon v-if="g.status === 'ok'" name="check" /><Icon v-else-if="g.status === 'error'" name="alert" /><i v-else /></span>
                <template v-if="g.steps.length === 1">
                  <span class="t">{{ g.task }}<small v-if="g.steps[0].target"> {{ g.steps[0].target }}</small></span>
                  <span class="r">{{ g.steps[0].attempts ? `check ${g.steps[0].attempts}` : stepMs(g.ms) }}</span>
                </template>
                <template v-else>
                  <details class="stack">
                    <summary><span class="t">{{ g.task }}</span><b>×{{ g.steps.length }}</b><Icon name="chev" /></summary>
                    <ol>
                      <li v-for="(s, n) in g.steps" :key="s.seq" :class="{ err: s.status === 'error' }">
                        <span class="t">{{ n + 1 }}. {{ s.target ?? s.task }}</span>
                        <span class="r">{{ s.status === 'error' ? 'failed' : s.status !== 'ok' ? s.status : s.attempts ? `check ${s.attempts}` : stepMs(s.ms) }}</span>
                      </li>
                    </ol>
                  </details>
                  <span class="r">{{ stepMs(g.ms) }}</span>
                </template>
                <span v-if="g.status === 'waiting'" class="d">The SAP job is still running.
                  <span class="waitbox"><span>Next check <b>{{ hm(resumeAt ?? (it.runId != null ? runInfo[it.runId]?.run.resume_at : null)) }}</b> {{ tz }}</span></span></span>
              </li>
            </ol>
            <p v-else-if="it.status === 'running'" class="d0 muted">Starting the workflow.</p>
            <ResultTables v-if="it.callId && it.status === 'ok'" :key="it.callId" :call-id="it.callId" />
            <AnalysisBlock v-if="analysisOf(it)" :analysis="analysisOf(it)!" />
            <div v-if="it.callId && (it.status === 'ok' || it.status === 'error')" class="rowx" style="padding:0 16px 10px"><a class="btn sm" :href="`api/tool-calls/${it.callId}/report.xlsx`" download>Download report (.xlsx)</a><span class="help">Input, result and status of this call.</span></div>
            <div v-if="it.command && it.status !== 'running' && it.status !== 'waiting'" class="rowx" style="padding:0 16px 10px"><button type="button" class="btn sm" :disabled="!!activeRun || sending" :aria-label="`Retry /${it.name}`" @click="retryItem(it)">Retry</button></div>
            <details class="io"><summary><Icon name="chev" />Input sent to the workflow</summary><pre>{{ JSON.stringify(it.input, null, 2) }}</pre></details>
            <details v-if="it.output" class="io" :open="(it.command && it.isError) || undefined"><summary><Icon name="chev" />{{ it.command ? (it.isError ? 'Command error' : 'Command result') : (it.isError ? 'Error returned to the model' : 'Result returned to the model') }}</summary><pre>{{ it.output }}</pre></details>
          </article>
        </template>
        <ThinkingLine v-if="activeRun" :phrases="thinkingPhrases(items)" />
      </div>
      <div v-else class="msgs"><p class="muted" style="margin:0">Choose a chat or start a new one.</p></div>

      <div v-if="current" class="composer">
        <section v-if="queue.items.length" class="queue" aria-label="Queued requests">
          <div class="qhead"><b>Queue ({{ queue.items.length }})</b>
            <template v-if="queue.paused"><span class="help bad" role="status">Paused. {{ queue.paused }}</span>
              <button type="button" class="btn sm" :disabled="queueBusy || !!activeRun" @click="resumeQueue(current.id)">Resume</button></template>
            <span v-else class="help">The next one starts when the current run ends.</span></div>
          <ol>
            <li v-for="q in queue.items" :key="q.id"><span :class="{ mono: q.kind === 'command' }">{{ queuedText(q) }}</span>
              <button type="button" class="btn sm" :disabled="queueBusy" :title="activeRun ? 'Stop the current run and start this one' : 'Start this one'" @click="runNow(current.id, q.id)">Run now</button>
              <button type="button" class="btn sm ghost" :disabled="queueBusy" aria-label="Remove from queue" @click="unqueue(current.id, q.id)">Remove</button></li>
          </ol>
        </section>
        <form class="box" @submit.prevent="send">
          <textarea ref="messageInput" v-model="text" rows="2" aria-label="Message" :readonly="sending"
                    aria-autocomplete="list" :aria-controls="suggestions.length ? 'command-suggestions' : undefined"
                    :aria-activedescendant="suggestions.length && commandIndex >= 0 ? `command-option-${commandIndex}` : undefined"
                    @input="trackCaret" @keyup="trackCaret" @click="trackCaret" @select="trackCaret"
                    @focus="suggestionsDismissed = false" @blur="suggestionsDismissed = true"
                    :placeholder="activeRun ? 'Message Sage. Enter adds to the queue.' : 'Message Sage'" @keydown="onKey" />
          <div v-if="suggestions.length || note" class="command-suggestions" @pointerdown.prevent>
            <ul v-if="suggestions.length" id="command-suggestions" role="listbox" aria-label="Slash command suggestions">
              <li v-for="(suggestion, index) in suggestions" :id="`command-option-${index}`" :key="suggestion.text"
                  role="option" :aria-selected="index === commandIndex" @click="chooseCommand(suggestion)">
                <b class="mono">{{ suggestion.label }}</b><small>{{ suggestion.detail }}</small>
              </li>
            </ul>
            <p v-if="note" role="status">{{ note }}</p>
          </div>
          <ul v-if="attached.length" class="attached" aria-label="Attached files">
            <li v-for="f in attached" :key="f.id"><span><b>{{ f.filename }}</b> <span class="help">{{ summary(f) }}</span>
              <span v-if="f.errors?.length" class="help bad block">{{ f.errors[0] }}</span></span>
              <button type="button" class="btn sm ghost" :aria-label="`Remove ${f.filename}`" @click="pending = pending.filter(x => x.id !== f.id)">Remove</button></li>
          </ul>
          <div class="tools">
            <input ref="fileInput" type="file" accept=".xlsx" multiple hidden @change="onFiles">
            <button type="button" class="btn sm" :disabled="uploading" @click="fileInput?.click()"><span v-if="uploading" class="spinner" />Attach Excel</button>
            <details class="tpl"><summary class="btn sm ghost">Templates</summary>
              <div class="menu"><a v-for="t in templates" :key="t[0]" :href="`api/templates/${t[0]}.xlsx`" download>{{ t[1] }}</a></div></details>
            <span class="sp" /><button v-if="activeRun" type="button" class="btn sm danger" :disabled="cancelling" @click="cancel"><span v-if="cancelling" class="spinner" />Stop</button>
            <button class="btn primary sm" :disabled="sending || !text.trim()">{{ activeRun ? 'Add to queue' : 'Send' }}</button></div>
        </form>
        <div class="hint">Sage can only run workflows that an admin has set up and enabled on a system that passes its health check. For role changes you can attach an Excel file or just describe the changes in the message.</div>
      </div>
    </div>

    <ConfirmModal :open="!!confirmDel" title="Delete this chat?" confirm-label="Delete chat"
      text="The chat disappears from your list. Its run records and the audit log are kept." @confirm="remove" @cancel="confirmDel = null" />
    <ConfirmModal :open="!!confirmRetry" title="Send this request again?" confirm-label="Send again"
      text="The earlier run of this request called a workflow that changes SAP. Sending it again may make the change again." @confirm="confirmedRetry" @cancel="confirmRetry = null" />
    <ConfirmModal :open="!!interrupt" title="Stop the change that is running?" confirm-label="Stop and run now"
      text="The current run changes SAP. Stopping it can leave the change half done: check the system afterwards." @confirm="confirmedInterrupt" @cancel="interrupt = null" />
  </section>
</template>
