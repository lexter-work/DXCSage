import { describe, expect, it } from 'vitest'
import { BUILTIN_COMMANDS, commandSuggestions, parseCommand, type Command } from './commands'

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
