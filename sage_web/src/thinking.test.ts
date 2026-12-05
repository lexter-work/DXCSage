import { describe, expect, it } from 'vitest'
import type { Item, ToolItem } from './messages'
import { MODEL, WAITING, WORKFLOW, thinkingPhrases } from './thinking'

const tool = (status: ToolItem['status'], command = false): ToolItem => ({ kind: 'tool', id: 't', name: 'wf', input: {}, steps: [], status, command })

describe('thinkingPhrases', () => {
  it('follows the real state of the run, so the line never claims work that is not happening', () => {
    const asked: Item = { kind: 'user', text: 'check TS3' }
    expect(thinkingPhrases([asked])).toBe(MODEL)
    expect(thinkingPhrases([asked, tool('running')])).toBe(WORKFLOW)
    expect(thinkingPhrases([asked, tool('waiting')])).toBe(WAITING)
    expect(thinkingPhrases([asked, tool('ok')])).toBe(MODEL)              // the model reads the result
    expect(thinkingPhrases([tool('ok', true)])).toBe(WORKFLOW)            // a slash command runs no model
    expect(thinkingPhrases([tool('running'), asked])).toBe(MODEL)         // a card left open by an earlier request
  })
})
