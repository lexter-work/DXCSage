interface Option { value: string; detail?: string; recent?: boolean }
interface InputField {
  name: string; required: boolean; label: string; list?: boolean
  options?: Option[]; lookup?: string | null; inner?: Record<string, string>
}
export interface Command { name: string; description: string; needs_system: boolean; input_fields: InputField[]; systems?: string[] }
// text replaces what is left of the caret; cursor is where the caret goes if not at its end; an optional one is not preselected
export interface CommandSuggestion { label: string; detail: string; text: string; cursor?: number; optional?: boolean }
export interface LookupRequest { command: string; kind: string; system_name: string; prefix: string; object: string }
export interface LookupResult { key: string; options: string[]; error: string | null }
interface Context { tail?: string; files?: { id: string; filename: string }[]; sap?: LookupResult | null }
interface Suggestions { items: CommandSuggestion[]; note: string; request: LookupRequest | null }

export const NO_LOOKUP = 'Cannot do SAP lookup for value suggestions.'
const NEEDS_CHARS = ['username', 'role', 'object']        // these tables are large: search only after 2 characters

export const BUILTIN_COMMANDS: Command[] = [
  { name: 'clear', description: 'Clear model context and keep earlier messages available.', needs_system: false, input_fields: [] },
  { name: 'compact', description: 'Use the selected model to summarize earlier messages for future turns.', needs_system: false, input_fields: [] },
]

// Preserve scalar strings for Pydantic and shell quoting for compound arguments.
function tokenize(text: string) {
  const tokens: { value: string; start: number; end: number }[] = []
  let start = -1, value = '', quote = '', danglingEscape = false
  const push = (end: number) => { tokens.push({ value, start, end }); start = -1; value = '' }

  for (let i = 0; i < text.length; i++) {
    const char = text[i]
    if (!quote && /\s/.test(char)) {
      if (start >= 0) push(i)
      continue
    }
    if (start < 0) start = i
    if (char === '\\' && quote !== "'") {
      const next = text[i + 1]
      if (next === undefined) { danglingEscape = true; break }
      if (!quote || next === '"' || next === '\\') { value += next; i++; continue }
    }
    if (char === quote) quote = ''
    else if (!quote && (char === '"' || char === "'")) quote = char
    else value += char
  }
  if (start >= 0) push(text.length)
  return { tokens, incomplete: !!quote || danglingEscape }
}

export function parseCommand(text: string, registry: Command[] = []) {
  const { tokens, incomplete } = tokenize(text.trimStart().slice(1))
  if (incomplete) throw new Error('Close the quote or complete the escape in your slash command.')
  const workflow = tokens[0]?.value
  if (!workflow) throw new Error('Enter a workflow name after /.')
  const listFields = new Set(registry.find(c => c.name === workflow)?.input_fields.filter(f => f.list).map(f => f.name))
  const params = new Map<string, unknown>()
  for (const { value } of tokens.slice(1)) {
    const split = value.indexOf('=')
    const name = value.slice(0, split)
    if (split < 1 || /\s/.test(name)) throw new Error('Use field=value for each command parameter.')
    if (params.has(name)) throw new Error(`Enter ${name} only once.`)
    const input = value.slice(split + 1)
    if (listFields.has(name)) {
      let array: unknown
      try { array = JSON.parse(input) } catch { /* Report the field and expected format below. */ }
      if (!Array.isArray(array)) throw new Error(`Enter a JSON array for ${name}, wrapped in single quotes.`)
      params.set(name, array)
    } else {
      params.set(name, input)
    }
  }
  return { workflow, params: Object.fromEntries(params) }
}

export function quoted(value: string) {
  return value && !/[\s"'\\]/.test(value) ? value : `"${value.replace(/["\\]/g, '\\$&')}"`
}
const inList = (value: string) => JSON.stringify(value).slice(1, -1).replace(/'/g, '\\u0027')   // inside '...' JSON
export const listArgument = (json: string) => `'${json.replace(/'/g, '\\u0027')}'`
const same = (a: string, b: string) => a.toLowerCase() === b.toLowerCase()
const starts = (value: string, typed: string) => value.toLowerCase().startsWith(typed.toLowerCase())

/** What to offer for the text left of the caret, and which SAP search that position needs. */
export function suggest(text: string, registry: Command[], context: Context = {}): Suggestions {
  const none: Suggestions = { items: [], note: '', request: null }
  const tail = context.tail ?? ''
  const draft = text.trimStart()
  if (!draft.startsWith('/')) return none
  const args = draft.slice(1)
  const { tokens, incomplete } = tokenize(args)
  const command = tokens[0]
  if (!command || command.end === args.length) {
    if (incomplete || /^\S/.test(tail)) return none
    return { ...none, items: registry.filter(c => c.name.startsWith(command?.value ?? '')).map(c => ({
      label: `/${c.name}`, detail: c.description, text: `/${c.name} `,
    })) }
  }

  const spec = registry.find(c => c.name === command.value)
  if (!spec) return none
  const fields: InputField[] = spec.needs_system
    ? [{ name: 'system_name', label: 'SAP system', required: true, options: (spec.systems ?? []).map(value => ({ value })) }, ...spec.input_fields]
    : spec.input_fields
  const last = tokens[tokens.length - 1]
  const partial = last.end === args.length ? last : null
  const all = tokenize((draft + tail).slice(1)).tokens.slice(1).filter(t => t.value.includes('='))

  if (partial?.value.includes('=')) {
    const name = partial.value.slice(0, partial.value.indexOf('='))
    const field = fields.find(f => f.name === name)
    if (!field) return none
    const typed = partial.value.slice(name.length + 1)
    const raw = args.slice(partial.start)
    const written = raw.slice(raw.indexOf('=') + 1)          // the value as written, with its quotes
    const before = draft.slice(0, partial.start + 1) + `${name}=`
    const system = all.find(t => t.value.startsWith('system_name='))?.value.slice('system_name='.length) ?? ''

    let kind = '', prefix = typed, object = '', closing = ''
    let put = (value: string) => before + (field.list ? listArgument(JSON.stringify([value])).slice(0, -2) : quoted(value))
    if (field.list && typed) {
      const key = /"(\w+)"\s*:\s*"([^"{}]*)$/.exec(written)
      const element = field.lookup ? /[[,]\s*"([^"{}:]*)$/.exec(written) : null
      const found = key && field.inner?.[key[1]] ? { kind: field.inner[key[1]], prefix: key[2] } : element ? { kind: field.lookup!, prefix: element[1] } : null
      kind = found?.kind ?? ''
      prefix = found?.prefix ?? ''
      if (kind === 'field') object = [...written.matchAll(/"object"\s*:\s*"([^"]*)"[^{}]*/g)].pop()?.[1] ?? ''
      put = value => text.slice(text.length - draft.length, text.length - prefix.length) + inList(value) + (tail.startsWith('"') ? '' : '"')
      if (field.lookup && /\[\s*("[^"{}]*"\s*,\s*)*"[^"{}]*"$/.test(written) && !tail.trim()) closing = `]'`
    } else {
      if (/^\S/.test(tail)) return none
      kind = field.lookup ?? ''
    }

    const files = (context.files ?? []).map(f => ({ value: f.id, detail: f.filename }))
    const local: Option[] = name === 'file_id' ? files : field.options ?? []
    const known = local.filter(o => starts(o.value, typed) || (name === 'file_id' && starts(o.detail ?? '', typed)))

    let request: LookupRequest | null = null, note = NO_LOOKUP, values: string[] = []
    if (kind) {
      if (!system) note = 'Enter system_name first for SAP lookup.'
      else if (kind === 'field' && !object) note = 'Enter "object" first for SAP lookup.'
      else if (NEEDS_CHARS.includes(kind) && prefix.length < 2) note = 'Type 2 characters for SAP lookup.'
      else {
        request = { command: spec.name, kind, system_name: system, prefix, object }
        const result = context.sap?.key === JSON.stringify(request) ? context.sap : null
        values = result?.options ?? []
        note = !result ? 'Searching SAP…' : result.error ? `SAP lookup failed: ${result.error}` : values.length ? '' : 'No SAP match.'
      }
    } else if (field.list && field.inner && Object.keys(field.inner).length) {
      note = `SAP lookup works inside the list, for ${Object.keys(field.inner).map(k => `"${k}"`).join(', ')}.`
    }

    const done = values.some(v => same(v, prefix)) || (!!typed && known.some(o => same(o.value, typed)))
    const items: CommandSuggestion[] = []
    if (!done) {
      for (const value of values) items.push({ label: value, detail: 'From SAP', text: put(value) })
      for (const o of known) {
        const full = before + (field.list ? listArgument(o.value) : quoted(o.value))
        const gap = full.indexOf('""', before.length)
        if (!items.some(i => i.text === full)) items.push({
          label: o.value, detail: o.detail ?? field.label, text: full,
          ...(field.list && gap >= 0 ? { cursor: gap + 1 } : {}), ...(o.recent && typed ? { optional: true } : {}),
        })
      }
    }
    if (closing) items.push({ label: closing, detail: 'Finish the list', text: text + closing })
    return { items, note, request }
  }

  if (incomplete) return none
  const used = new Set([...tokens.slice(1).filter(t => t.value.includes('=')), ...all].map(t => t.value.split('=', 1)[0]))
  const start = partial ? draft.slice(0, partial.start + 1) : draft
  if (/^\S/.test(tail)) return none
  return { ...none, items: fields.filter(f => !used.has(f.name) && f.name.startsWith(partial?.value ?? ''))
    .sort((a, b) => Number(b.required) - Number(a.required))
    .map(f => ({ label: `${f.name}=`, detail: `${f.label}${f.required ? ' (required)' : ''}${f.list ? ' · JSON array in single quotes' : ''}`, text: `${start}${f.name}=` })) }
}

export const commandSuggestions = (text: string, registry: Command[]) => suggest(text, registry).items
