import { describe, expect, it } from 'vitest'
import { parseCommand, type Command } from './commands'
import { buildItems, type Item } from './messages'
import { commandText, planRetry } from './retry'

const registry: Command[] = [{ name: 'change', description: '', needs_system: true, input_fields: [
  { name: 'changes', label: 'Changes', required: false, list: true }, { name: 'confirmed', label: 'Confirmed', required: true },
] }]
const command = (name: string, input: object): Item => ({ kind: 'tool', id: 'c', name, input, command: true, status: 'error', steps: [], runId: 1 })

describe('retry', () => {
  it('writes a command that parses back to the same parameters', () => {
    const params = { system_name: 'QA Central', changes: [{ role: "O'Brien role" }], file_id: null, policy_name: 'a "b"' }
    const text = commandText('change', params)
    expect(text).not.toContain('file_id')
    expect(parseCommand(text, registry).params).toEqual({ system_name: 'QA Central', changes: [{ role: "O'Brien role" }], policy_name: 'a "b"' })
    expect(commandText('change', { changes: [] })).toBe('/change')
  })

  it('runs a read-only command again, but only drafts one that writes', () => {
    expect(planRetry(command('sap_sum_status', { system_name: 'TS3' }), [], registry))
      .toEqual({ do: 'command', command: { workflow: 'sap_sum_status', params: { system_name: 'TS3' } } })
    const change = planRetry(command('change', { system_name: 'TS3' }), [], registry)
    expect(change).toMatchObject({ do: 'draft', text: '/change system_name=TS3' })
    expect(planRetry(command('sap_record_policy_review', {}), [], [])?.do).toBe('draft')
  })

  it('asks before sending a request again when its run made a change', () => {
    const items = buildItems([
      { id: 1, run_id: 7, role: 'user', content: '[{"type":"text","text":"look"}]' },
      { id: 2, run_id: 8, role: 'user', content: '[{"type":"text","text":"yes, apply"}]' },
      { id: 3, run_id: 8, role: 'assistant', content: '[{"type":"tool_use","id":"t","name":"change","input":{}}]' },
    ])
    expect(planRetry(items[0], items, registry)).toEqual({ do: 'text', text: 'look' })
    expect(planRetry(items[1], items, registry)).toEqual({ do: 'confirm', text: 'yes, apply' })
  })
})
