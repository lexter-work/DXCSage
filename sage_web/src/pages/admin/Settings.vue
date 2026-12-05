<script setup lang="ts">
import { computed, onMounted, ref, useId } from 'vue'
import { get, post, put } from '../../api'
import Drawer from '../../components/Drawer.vue'
import HelpBody from '../../components/HelpBody.vue'
import HelpPopover from '../../components/HelpPopover.vue'
import Icon from '../../components/Icon.vue'
import PageSplit from '../../components/PageSplit.vue'
import { SETTINGS_HELP } from '../../settingsHelp'
import { toast } from '../../toast'

const groups = [
  { id: 'providers', name: 'Providers', icon: 'settings', hint: 'API keys and models',
    description: 'Manage provider credentials, the chat model, available models, and reply limits.', prefixes: ['providers.', 'chat.'] },
  { id: 'agent', name: 'Agent and waiting', icon: 'runs', hint: 'Run and wait limits',
    description: 'Set run limits and polling intervals for workflows that wait on SAP.', prefixes: ['agent.', 'wait.'] },
  { id: 'sap', name: 'SAP and health', icon: 'systems', hint: 'Reads and checks',
    description: 'Set table read limits and how long health checks stay fresh.', prefixes: ['sap.', 'health.'] },
  { id: 'workflows', name: 'Workflows', icon: 'workflows', hint: 'Rules and prerequisites',
    description: 'Manage workflow prerequisites, role changes, and safeguards.', prefixes: ['workflows.', 'readiness.', 'sod.', 'addon.', 'rolechange.'] },
  { id: 'email', name: 'Email notifications', icon: 'chat', hint: 'Delivery and reminders',
    description: 'Configure mail delivery, reminders, and digests.', prefixes: ['email.'] },
] as const

const labels: Record<string, string> = {
  'providers.anthropic_api_key': 'Claude API key',
  'providers.openai_api_key': 'OpenAI API key',
  'providers.bedrock_region': 'Bedrock AWS region',
  'providers.bedrock_access_key_id': 'Bedrock access key ID',
  'providers.bedrock_secret_access_key': 'Bedrock secret access key',
  'providers.models': 'Available models',
  'chat.model': 'Chat model',
  'providers.max_tokens': 'Max tokens per reply',
  'agent.max_turns': 'Max agent turns',
  'wait.backoff': 'Polling intervals',
  'wait.max_wait': 'Max wait time',
  'sap.rowcount_cap': 'Max rows per SAP read',
  'health.max_age': 'Health check freshness',
  'workflows.disabled': 'Disabled workflows',
  'readiness.prerequisite_notes': 'Readiness Check SAP Notes',
  'addon.protected_components': 'Protected SAP components',
  'addon.categories': 'Saved add-on categories',
  'sod.matrix': 'Segregation of duties rules',
  'rolechange.max_entries': 'Role change entry limit',
  'rolechange.policy': 'Role change policy',
  'email.enabled': 'Send workflow emails',
  'email.smtp_host': 'SMTP server',
  'email.smtp_port': 'SMTP port',
  'email.security': 'SMTP security',
  'email.smtp_user': 'SMTP username',
  'email.smtp_password': 'SMTP password',
  'email.from_address': 'From address',
  'email.reminder_minutes': 'Reminder interval',
  'email.digest_hour_utc': 'Daily digest hour (UTC)',
}
const credentialNames: Record<string, string> = {
  'providers.anthropic_api_key': 'key',
  'providers.openai_api_key': 'key',
  'providers.bedrock_access_key_id': 'key',
  'providers.bedrock_secret_access_key': 'key',
  'email.smtp_password': 'password',
}
const countLabels: Record<string, string> = {
  'providers.models': 'model',
  'wait.backoff': 'interval',
  'workflows.disabled': 'workflow',
  'addon.protected_components': 'component',
  'sod.matrix': 'rule',
  'readiness.prerequisite_notes': 'note',
}
const units: Record<string, string> = {
  'wait.max_wait': 's',
  'health.max_age': 's',
  'email.reminder_minutes': 'min',
}

type Setting = { key: string; label: string; value: unknown; credential?: string; set: boolean }
const raw = ref<Record<string, unknown>>({})
const search = ref('')
const category = ref<(typeof groups)[number]['id']>('providers')
const state = ref<'loading' | 'ready' | 'failed'>('loading')
const busy = ref<'sync' | 'save' | null>(null)
const editing = ref<Setting | null>(null)
const draft = ref('')
const validation = ref('')
const editorFormId = useId()
type Slot = { slot: string; label: string; model: string | null }
const slots = ref<Slot[]>([])
const slotText = (s: Slot) => `${s.label} (${s.model ?? 'not in the model list'})`
const loadSlots = async () => { slots.value = await get<Slot[]>('api/settings/chat-slots') }

function isSet(value: unknown) {
  return typeof value === 'object' && value !== null && 'set' in value && value.set === true
}

const sections = computed(() => {
  const query = search.value.trim().toLowerCase()
  const settings: Setting[] = Object.entries(raw.value).map(([key, value]) => ({
    key, value, label: labels[key] ?? key, credential: credentialNames[key], set: isSet(value),
  }))
  return groups.map(group => ({
    ...group,
    items: settings.filter(item => group.prefixes.some(prefix => item.key.startsWith(prefix)) &&
      `${item.key} ${item.label} ${group.name}`.toLowerCase().includes(query)),
  })).filter(group => group.items.length)
})
const selected = computed(() => sections.value.find(group => group.id === category.value) ?? sections.value[0])
const count = computed(() => sections.value.reduce((total, group) => total + group.items.length, 0))
const missingProviders = computed(() => [
  ['providers.anthropic_api_key', 'Claude'],
  ['providers.openai_api_key', 'GPT'],
].filter(([key]) => Object.hasOwn(raw.value, key) && !isSet(raw.value[key])).map(([, name]) => name))

function valueSummary({ key, value }: Setting) {
  const slot = key === 'chat.model' ? slots.value.find(s => s.slot === value) : undefined
  if (slot) return slotText(slot)
  if (value === '') return 'Empty'
  if (typeof value === 'number' && units[key]) return `${value} ${units[key]}`
  if (value && typeof value === 'object') {
    const list = key === 'readiness.prerequisite_notes' && 'notes' in value ? value.notes
      : key === 'sod.matrix' && 'conflicts' in value ? value.conflicts : value
    const label = countLabels[key]
    const entries = Object.values(value)
    if (key === 'addon.categories') return `${entries.length} ${entries.length === 1 ? 'component' : 'components'}`
    if (key === 'providers.models' && !Array.isArray(value) && entries.every(Array.isArray)) {
      const size = entries.flat().length
      return `${size} ${size === 1 ? 'model' : 'models'}`
    }
    if (Array.isArray(list) && label) return `${list.length} ${label}${list.length === 1 ? '' : 's'}`
  }
  return typeof value === 'string' ? value : JSON.stringify(value)
}

function editAction(item: Setting) {
  return item.credential ? `${item.set ? 'Replace' : 'Add'} ${item.credential}` : 'Edit'
}

async function load() {
  state.value = 'loading'
  try {
    raw.value = await get<Record<string, unknown>>('api/settings')
    await loadSlots()
    state.value = 'ready'
  } catch (error) {
    state.value = 'failed'
    toast(error)
  }
}

async function syncModels() {
  if (busy.value || editing.value || state.value !== 'ready') return
  busy.value = 'sync'
  try {
    const { models, errors } = await post<{ models: unknown; errors: Record<string, string> }>('api/settings/providers/sync-models', {})
    raw.value['providers.models'] = models
    await loadSlots()
    toast(Object.keys(errors).length ? `Synced, but: ${Object.values(errors).join('; ')}` : 'Model list synced')
  } catch (error) {
    toast(error)
  } finally {
    busy.value = null
  }
}

const plain = (key: string) => key === 'chat.model' || key === 'providers.bedrock_region'     // stored as typed, not JSON

function open(item: Setting) {
  if (busy.value) return
  editing.value = item
  draft.value = item.credential ? '' : plain(item.key) ? String(item.value) : JSON.stringify(item.value, null, 2)
  validation.value = ''
}

function close() {
  if (busy.value !== 'save') {
    draft.value = ''
    editing.value = null
  }
}

async function save() {
  const item = editing.value
  if (!item || busy.value) return
  let value: unknown = draft.value
  if (!item.credential && !plain(item.key)) {
    try {
      value = JSON.parse(draft.value)
    } catch {
      validation.value = 'Enter valid JSON to save this setting.'
      return
    }
  }
  validation.value = ''
  busy.value = 'save'
  try {
    await put('api/settings', { key: item.key, value })
    raw.value[item.key] = item.credential ? { set: Boolean(value) } : value
    editing.value = null
    draft.value = ''
    toast('Saved')
    if (item.key === 'providers.models') await loadSlots()
  } catch (error) {
    toast(error)
  } finally {
    busy.value = null
  }
}

onMounted(load)
</script>

<template>
  <section class="page">
    <PageSplit label="Settings catalog" sidebar-label="categories" :available="!!selected">
      <template #search>
        <input v-model="search" class="field" type="search" aria-label="Search settings by name or key"
               placeholder="Search settings">
      </template>
      <template #summary>
        <span v-if="state === 'ready'" class="toolbar-meta" role="status">{{ count }} {{ count === 1 ? 'setting' : 'settings' }}</span>
      </template>
      <template #actions>
        <button class="btn" type="button" :disabled="state !== 'ready' || busy !== null || !!editing" @click="syncModels">
          <span v-if="busy === 'sync'" class="spinner" />
          {{ busy === 'sync' ? 'Syncing models…' : 'Sync models from API' }}
        </button>
      </template>
      <template #before>
        <div v-if="missingProviders.length" class="callout credentials">
          <span><strong>{{ missingProviders.join(' and ') }}
            {{ missingProviders.length === 1 ? 'is' : 'are' }} unavailable for new chats.</strong>
            Add {{ missingProviders.length === 1 ? 'the missing API key' : 'the missing API keys' }} under Providers.</span>
        </div>
      </template>
      <template #sidebar>
        <h2 id="settings-categories" class="category-heading">Categories</h2>
        <div role="group" aria-labelledby="settings-categories">
          <button v-for="group in sections" :key="group.id" class="category" type="button"
                  :aria-pressed="selected?.id === group.id" @click="category = group.id">
            <Icon :name="group.icon" />
            <strong>{{ group.name }}</strong>
            <small>{{ group.hint }}</small>
            <span class="mono category-count" :aria-label="`${group.items.length} settings`">{{ group.items.length }}</span>
          </button>
        </div>
      </template>

      <p v-if="state === 'loading'" class="empty muted" role="status">Loading settings…</p>
      <div v-else-if="state === 'failed'" class="panel empty">
        <p role="status">Could not load settings.</p>
        <button class="btn sm" type="button" @click="load">Retry</button>
      </div>
      <article v-else-if="selected" class="settings-detail" aria-labelledby="settings-category-title">
        <header class="group-head">
          <h2 id="settings-category-title">{{ selected.name }}</h2>
          <p>{{ selected.description }}</p>
        </header>
        <div v-for="item in selected.items" :key="item.key" class="setting-row">
          <div class="setting-name">
            <div class="setting-heading">
              <h3>{{ item.label }}</h3>
              <HelpPopover v-if="SETTINGS_HELP[item.key]" :title="item.label" :help="SETTINGS_HELP[item.key]" />
            </div>
            <code v-if="item.label !== item.key" class="mono muted setting-key">{{ item.key }}</code>
          </div>
          <div class="setting-value">
            <span v-if="item.credential" class="pill" :class="item.set ? 'ok' : 'warn'">{{ item.set ? 'Set' : 'Not set' }}</span>
            <span v-else class="mono value-preview">{{ valueSummary(item) }}</span>
          </div>
          <button class="btn sm" type="button" :disabled="busy === 'sync'"
                  :aria-label="`${editAction(item)} · ${item.label}`" @click="open(item)">{{ editAction(item) }}</button>
        </div>
      </article>
      <p v-else class="empty muted" role="status">{{ search.trim() ? 'No settings match your search.' : 'No settings available.' }}</p>
    </PageSplit>

    <Drawer :open="!!editing" :title="editing?.label ?? ''" @close="close">
      <template v-if="editing">
        <code class="mono muted setting-key">{{ editing.key }}</code>
        <div v-if="SETTINGS_HELP[editing.key]" class="drawerhelp"><HelpBody :help="SETTINGS_HELP[editing.key]" /></div>
        <form :id="editorFormId" @submit.prevent="save">
          <label v-if="editing.credential" class="lbl">
            New secret value (never shown again)
            <input v-model="draft" class="field" type="password" autocomplete="new-password" :disabled="busy === 'save'">
          </label>
          <label v-else-if="editing.key === 'chat.model'" class="lbl">
            Model for all chats
            <select v-model="draft" class="field" :disabled="busy === 'save'">
              <option v-for="s in slots" :key="s.slot" :value="s.slot" :disabled="!s.model">{{ slotText(s) }}</option>
            </select>
          </label>
          <label v-else class="lbl">
            Value (JSON)
            <textarea v-model="draft" class="field mono json-field" rows="12" spellcheck="false"
                      :disabled="busy === 'save'" :aria-invalid="validation ? 'true' : undefined"
                      :aria-describedby="validation ? editorFormId + '-error' : undefined" @input="validation = ''" />
          </label>
          <p v-if="validation" :id="editorFormId + '-error'" class="validation" role="alert">{{ validation }}</p>
        </form>
        <div class="callout info">
          {{ editing.credential ? 'Stored encrypted with the master key. The current value is never shown.'
             : editing.key === 'chat.model' ? 'The change is written to the audit log.'
             : 'Saved values are validated as JSON. The change is written to the audit log.' }}
        </div>
      </template>
      <template #footer>
        <button class="btn" type="button" :disabled="busy === 'save'" @click="close">Cancel</button>
        <button class="btn primary" type="submit" :form="editorFormId" :disabled="busy === 'save'">
          <span v-if="busy === 'save'" class="spinner" />{{ busy === 'save' ? 'Saving…' : 'Save' }}
        </button>
      </template>
    </Drawer>
  </section>
</template>

<style scoped>
h2,h3,p { margin:0 }
.credentials { margin-bottom:14px }
.category-heading { padding:12px 14px; font-size:12px; color:var(--ink-2); border-bottom:1px solid var(--line) }
.category {
  display:grid; grid-template-columns:auto minmax(0,1fr) auto; align-items:center;
  width:100%; gap:0 9px; padding:11px 14px; border:0; border-bottom:1px solid var(--line);
  background:none; cursor:pointer; text-align:start;
}
.category:last-child { border-bottom:0 }
.category:hover { background:var(--panel) }
.category:focus-visible { outline-offset:-3px }
.category[aria-pressed=true] { background:color-mix(in srgb,var(--accent) 8%,var(--panel)); box-shadow:inset 3px 0 var(--accent) }
.category[aria-pressed=true] strong { color:var(--accent) }
.category small { grid-column:2; color:var(--ink-2); font-size:12px }
.category-count { grid-column:3; grid-row:1/3; color:var(--ink-2) }
.settings-detail { container-type:inline-size }
.group-head { padding:17px 20px 14px; border-bottom:1px solid var(--line) }
.group-head h2 { font-size:20px; font-weight:650; letter-spacing:-.025em }
.group-head p { margin-top:4px; color:var(--ink-2); font-size:13px }
.setting-row {
  display:grid; grid-template-columns:minmax(0,1fr) minmax(78px,24%) 128px;
  gap:8px 16px; align-items:center; padding:12px 20px; border-bottom:1px solid var(--line);
}
.setting-row:last-child { border-bottom:0 }
.setting-row > .btn { justify-self:end }
.setting-heading { display:flex; align-items:center; gap:5px }
.setting-heading h3 { font-size:13.5px; font-weight:650; overflow-wrap:anywhere }
.setting-key { overflow-wrap:anywhere }
.setting-name .setting-key { font-size:11px }
.value-preview { display:block; overflow:hidden; text-overflow:ellipsis; white-space:nowrap }
.empty { padding:20px }
.empty .btn { margin-top:8px }
.json-field { height:auto; padding:8px 10px; resize:vertical }
.validation { margin-top:6px; color:var(--warn); font-size:13px }
@container (max-width:420px) {
  .group-head,.setting-row { padding-inline:12px }
  .setting-row { grid-template-columns:minmax(0,1fr) auto }
  .setting-name { grid-column:1/-1 }
}
</style>
