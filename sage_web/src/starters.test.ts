import { describe, expect, it } from 'vitest'
import { parseCommand, type Command } from './commands'
import { starters } from './starters'

const command = (name: string, systems: string[]): Command => ({ name, description: '', needs_system: true, systems, input_fields: [] })

describe('new chat starters', () => {
  it('offers only what is enabled, on the first system, as text that parses', () => {
    const list = starters([command('sap_sum_status', ['QA Central', 'TS3']), command('sap_user_sod_check', []), command('other', ['TS3'])])
    expect(list.map(s => s.title)).toEqual(['Check upgrade (SUM) status'])
    expect(parseCommand(list[0].text).params).toEqual({ system_name: 'QA Central' })
    expect(starters([])).toEqual([])
  })
})
