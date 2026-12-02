interface InputField { name: string; required: boolean; label: string; list?: boolean }
export interface Command { name: string; description: string; needs_system: boolean; input_fields: InputField[] }
export interface CommandSuggestion { label: string; detail: string; text: string }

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

export function commandSuggestions(text: string, registry: Command[]): CommandSuggestion[] {
  const draft = text.trimStart()
  if (!draft.startsWith('/')) return []
  const args = draft.slice(1)
  const { tokens, incomplete } = tokenize(args)
  if (incomplete) return []
  const command = tokens[0]
  if (!command || command.end === args.length) {
    return registry.filter(c => c.name.startsWith(command?.value ?? '')).map(c => ({
      label: `/${c.name}`, detail: c.description, text: `/${c.name} `,
    }))
  }

  const spec = registry.find(c => c.name === command.value)
  if (!spec) return []
  const tail = tokens[tokens.length - 1]
  const partial = tail.end === args.length ? tail : null
  if (partial?.value.includes('=')) return []
  const used = new Set(tokens.slice(1).filter(t => t.value.includes('=')).map(t => t.value.split('=', 1)[0]))
  const fields = spec.needs_system
    ? [{ name: 'system_name', label: 'SAP system', required: true, list: false }, ...spec.input_fields]
    : [...spec.input_fields]
  const before = partial ? draft.slice(0, partial.start + 1) : draft
  return fields.filter(f => !used.has(f.name) && f.name.startsWith(partial?.value ?? ''))
    .sort((a, b) => Number(b.required) - Number(a.required))
    .map(f => ({ label: `${f.name}=`, detail: `${f.label}${f.required ? ' (required)' : ''}${f.list ? ' · JSON array in single quotes' : ''}`, text: `${before}${f.name}=` }))
}
