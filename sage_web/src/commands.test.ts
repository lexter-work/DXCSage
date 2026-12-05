import { describe, expect, it } from 'vitest'
import { BUILTIN_COMMANDS, NO_LOOKUP, commandSuggestions, parseCommand, suggest, type Command } from './commands'

const registry: Command[] = [{
  name: 'check', description: 'Check the system', needs_system: true,
  input_fields: [{ name: 'note', required: false, label: 'Note' }, { name: 'limit', required: true, label: 'Limit' }],
}]

describe('slash commands', () => {
  it('retains quoted and escaped values for server-side coercion', () => {
    expect(parseCommand(`/check system_name="QA Central" note='a=b' limit=10 empty="" extra=two\\ words`)).toEqual({
      workflow: 'check', params: { system_name: 'QA Central', note: 'a=b', limit: '10', empty: '', extra: 'two words' },
    })
  })

  it('rejects missing assignments, duplicates and unfinished quotes', () => {
    for (const draft of ['/check xyz', '/check limit=1 limit=2', '/check note="unfinished']) {
      expect(() => parseCommand(draft)).toThrow()
    }
  })

  it('suggests eligible names then unused fields, with required fields first', () => {
    expect(commandSuggestions('/ch', registry).map(s => s.label)).toEqual(['/check'])
    expect(commandSuggestions('/other ', registry)).toEqual([])
    expect(commandSuggestions('/check ', registry).map(s => s.label)).toEqual(['system_name=', 'limit=', 'note='])
    expect(commandSuggestions('/check system_name="QA Central" l', registry)[0]?.text).toBe('/check system_name="QA Central" limit=')
    expect(commandSuggestions('/check note="QA ', registry)).toEqual([])
  })

  const lookups: Command[] = [{
    name: 'sod', description: 'SoD', needs_system: true, systems: ['QA Central', 'TS3'],
    input_fields: [
      { name: 'username', label: 'User', required: true, lookup: 'username', options: [{ value: 'JSMITH2', recent: true }] },
      { name: 'note', label: 'Note', required: false },
      { name: 'changes', label: 'Changes', required: false, list: true, inner: { role: 'role' }, options: [{ value: '[{"role":"","action":"assign"}]' }] },
      { name: 'components', label: 'Components', required: false, list: true, lookup: 'component' },
    ],
  }]
  const sap = (text: string, options: string[], tail = '') => {
    const { request } = suggest(text, lookups, { tail })
    return suggest(text, lookups, { tail, sap: { key: JSON.stringify(request), options, error: null } })
  }

  it('suggests values, quoting them, and says where SAP cannot be asked', () => {
    const systems = suggest('/sod system_name=', lookups)
    expect(systems.items.map(s => s.text)).toEqual(['/sod system_name="QA Central"', '/sod system_name=TS3'])
    expect(systems.note).toBe(NO_LOOKUP)
    expect(suggest('/sod system_name="QA C', lookups).items.map(s => s.label)).toEqual(['QA Central'])
    expect(suggest('/sod system_name=TS3', lookups).items).toEqual([])                  // complete: Enter sends
    expect(suggest('/sod note=', lookups)).toMatchObject({ items: [], note: NO_LOOKUP, request: null })
  })

  it('asks SAP for values that live there', () => {
    expect(suggest('/sod username=JS', lookups).note).toContain('system_name first')
    expect(suggest('/sod system_name=TS3 username=J', lookups).note).toContain('2 characters')
    const found = sap('/sod system_name=TS3 username=JS', ['JSMITH'])
    expect(found.request).toMatchObject({ command: 'sod', kind: 'username', system_name: 'TS3', prefix: 'JS' })
    expect(found.items[0].text).toBe('/sod system_name=TS3 username=JSMITH')
    expect(found.items[1]).toMatchObject({ label: 'JSMITH2', optional: true })         // an old value never takes over Enter
  })

  it('works inside JSON lists, also in the middle of a filled-in template', () => {
    const template = suggest('/sod system_name=TS3 changes=', lookups).items[0]
    expect(template.text.slice(0, template.cursor)).toBe(`/sod system_name=TS3 changes='[{"role":"`)
    const inside = sap(`/sod system_name=TS3 changes='[{"role":"Z_`, ['Z_AP'], `","action":"assign"}]'`)
    expect(inside.items[0].text).toBe(`/sod system_name=TS3 changes='[{"role":"Z_AP`)
    expect(sap('/sod system_name=TS3 components=', ['SLT']).items[0].text).toBe(`/sod system_name=TS3 components='["SLT"`)
    expect(sap(`/sod system_name=TS3 components='["SLT","D`, ['DMIS']).items[0].text).toBe(`/sod system_name=TS3 components='["SLT","DMIS"`)
    expect(suggest(`/sod system_name=TS3 components='["SLT"`, lookups).items.map(s => s.text)).toEqual([`/sod system_name=TS3 components='["SLT"]'`])
  })

  it('suggests context commands without requiring the workflow registry', () => {
    expect(commandSuggestions('/', BUILTIN_COMMANDS).map(s => s.label)).toEqual(['/clear', '/compact'])
    expect(commandSuggestions('/compact ', BUILTIN_COMMANDS)).toEqual([])
    expect(parseCommand('/clear')).toEqual({ workflow: 'clear', params: {} })
  })

  it('parses schema-listed arrays of objects and keeps JSON-looking scalar values as text', () => {
    const commands: Command[] = [{ ...registry[0], input_fields: [
      ...registry[0].input_fields, { name: 'changes', label: 'Changes', required: true, list: true },
    ] }]
    expect(parseCommand(`/check changes='[{"role":"QA Tester"}]' note='[1]'`, commands).params)
      .toEqual({ changes: [{ role: 'QA Tester' }], note: '[1]' })
    expect(() => parseCommand(`/check changes='{"role":"QA"}'`, commands)).toThrow('JSON array for changes')
    expect(() => parseCommand('/check changes=invalid', commands)).toThrow('JSON array for changes')
  })
})
