import { describe, expect, it } from 'vitest'
import { applyEvent, buildItems, groupSteps, stackSteps, type Item, type Msg, type RunDetail, type StepStatus, type StepView, type ToolItem } from './messages'

const msg = (id: number, run_id: number | null, role: 'user' | 'assistant', content: unknown[]): Msg =>
  ({ id, run_id, role, content: JSON.stringify(content) })

const history: Msg[] = [
  msg(1, 1, 'user', [{ type: 'text', text: 'check TS3' }]),
  msg(2, 1, 'assistant', [{ type: 'text', text: 'on it' }, { type: 'tool_use', id: 'c1', name: 'wf', input: { system_name: 'TS3' } }]),
  msg(3, 1, 'user', [{ type: 'tool_result', tool_use_id: 'c1', content: '{"ok":1}', is_error: false }]),
  msg(4, 1, 'assistant', [{ type: 'text', text: 'done' }]),
]

const row = (seq: number, kind: string, attempt: number, name: string, status: string, at: string) =>
  ({ seq, kind, attempt, name, status, created_at: at })

describe('buildItems', () => {
  it('turns stored blocks into chat items and attaches tool results', () => {
    const items = buildItems(history)
    expect(items.map(i => i.kind)).toEqual(['user', 'assistant', 'tool', 'assistant'])
    const tool = items[2] as ToolItem
    expect(tool.status).toBe('ok')
    expect(tool.output).toBe('{"ok":1}')
  })
  it('marks a failed tool result as error', () => {
    const m = [...history]
    m[2] = msg(3, 1, 'user', [{ type: 'tool_result', tool_use_id: 'c1', content: 'boom', is_error: true }])
    expect((buildItems(m)[2] as any).status).toBe('error')
  })
  it('opens a legacy add-on result and hides its work order', () => {
    const name = 'sap_addon_uninstall_guide'
    const saved = '{"components":[{"component":"NXI","work_order":"LEGACY ORDER","risk":"LOW"}]}'
    const analysis = '\n\nAgent analysis by Reviewer (AI-generated):\nLow risk.'
    const messages = [
      msg(1, 1, 'assistant', [{ type: 'tool_use', id: 'c1', name, input: {} }]),
      msg(2, 1, 'user', [{ type: 'tool_result', tool_use_id: 'c1', content: saved + analysis }]),
    ]
    expect(buildItems(messages)).toMatchObject([
      { output: '{"components":[{"component":"NXI","risk":"LOW"}]}' + analysis },
    ])
  })
  it('hides the active run but keeps its user text (it is rebuilt from events)', () => {
    expect(buildItems(history, 1).map(i => i.kind)).toEqual(['user'])
  })
  it('marks command cards and restores their result from the stored call', () => {
    const invocation = msg(5, 2, 'user', [{ type: 'command', id: 'cmd-2', name: 'check', input: {} }])
    const detail: RunDetail = {
      run: { id: 2, status: 'done', started_at: 'a', ended_at: 'b', resume_at: null, tokens_in: 0, tokens_out: 0, error: null },
      tool_calls: [{ id: 3, provider_call_id: 'cmd-2', workflow: 'check', status: 'ok', output: '{"ok":true}',
        started_at: 'a', ended_at: 'b', system: null, steps: [] }],
    }
    expect(buildItems([invocation], null, { 2: detail })).toMatchObject([
      { kind: 'tool', command: true, status: 'ok', callId: 3, output: '{"ok":true}' },
    ])
    const live = buildItems([invocation], 2)
    applyEvent(live, { type: 'tool_start', data: { workflow: 'check', input: {}, command: true } })
    expect(live).toMatchObject([{ kind: 'tool', command: true, status: 'running' }])
  })
  it('adds system, steps and the waiting state from run details', () => {
    const info: Record<number, RunDetail> = {
      1: {
        run: { id: 1, status: 'waiting', started_at: 'a', ended_at: null, resume_at: 'x', tokens_in: 5, tokens_out: 2, error: null },
        tool_calls: [{
          provider_call_id: 'c1', workflow: 'wf', status: 'waiting', started_at: '2026-01-01T00:00:00+00:00', ended_at: null,
          system: { label: 'TS3', sid: 'S4H', client: '100' },
          steps: [row(1, 'task', 0, 'rc.start_analysis', 'ok', '2026-01-01T00:00:00+00:00'),
                  row(2, 'poll', 0, 'sap.job_status', 'ok', '2026-01-01T00:00:03+00:00'),
                  row(2, 'poll', 1, 'sap.job_status', 'ok', '2026-01-01T00:05:03+00:00')],
        }],
      },
    }
    const t = buildItems(history.slice(0, 2), null, info)[2] as ToolItem
    expect(t.system?.label).toBe('TS3')
    expect(t.status).toBe('waiting')
    expect(t.steps.map(s => [s.task, s.status, s.attempts])).toEqual([['rc.start_analysis', 'ok', 0], ['sap.job_status', 'waiting', 2]])
    expect(t.steps[0].ms).toBe(3000)
  })
})

describe('groupSteps', () => {
  it('counts checks of a polled step and keeps one row per step', () => {
    const g = groupSteps([row(1, 'poll', 0, 'p', 'ok', 'a'), row(1, 'poll', 1, 'p', 'running', 'b')])
    expect(g).toHaveLength(1)
    expect(g[0]).toMatchObject({ attempts: 2, status: 'running' })
  })
})

describe('applyEvent', () => {
  it('appends text, starts a new text item after a tool card, tracks steps, timing and end', () => {
    const items: Item[] = []
    applyEvent(items, { type: 'text', data: { text: 'he' } })
    applyEvent(items, { type: 'text', data: { text: 'llo' } })
    applyEvent(items, { type: 'tool_start', data: { workflow: 'wf', input: { a: 1 } }, ts: '2026-01-01T00:00:00+00:00' })
    applyEvent(items, { type: 'tool_step', data: { workflow: 'wf', task: 'sap.read_table', seq: 1, kind: 'task', status: 'running' }, ts: '2026-01-01T00:00:01+00:00' })
    applyEvent(items, { type: 'tool_step', data: { workflow: 'wf', task: 'sap.read_table', seq: 1, kind: 'task', status: 'ok' }, ts: '2026-01-01T00:00:03+00:00' })
    applyEvent(items, { type: 'tool_step', data: { workflow: 'wf', task: 'sap.job_status', seq: 2, kind: 'poll', status: 'running' }, ts: '2026-01-01T00:00:04+00:00' })
    applyEvent(items, { type: 'tool_step', data: { workflow: 'wf', task: 'sap.job_status', seq: 2, kind: 'poll', status: 'ok' }, ts: '2026-01-01T00:00:05+00:00' })
    applyEvent(items, { type: 'waiting', data: { workflow: 'wf', resume_at: '2026-01-01T00:00:10+00:00' } })
    const tool = items[1] as ToolItem
    expect(tool.status).toBe('waiting')
    expect(tool.steps.map(s => [s.seq, s.status, s.attempts, s.ms])).toEqual([[1, 'ok', 0, 2000], [2, 'waiting', 1, undefined]])
    applyEvent(items, { type: 'tool_end', data: { workflow: 'wf', status: 'ok' }, ts: '2026-01-01T00:10:00+00:00' })
    applyEvent(items, { type: 'text', data: { text: 'next' } })
    expect(items.map(i => i.kind)).toEqual(['assistant', 'tool', 'assistant'])
    expect((items[0] as any).text).toBe('hello')
    expect(tool.status).toBe('ok')
    expect(tool.steps.every(s => s.status === 'ok')).toBe(true)
  })
})

describe('a run that did not end well', () => {
  const run = (status: string, error: string | null): Record<number, RunDetail> => ({
    1: { run: { id: 1, status, error, started_at: 't', ended_at: 't', resume_at: null, tokens_in: 0, tokens_out: 0 }, tool_calls: [] },
  })
  it('says why under the request, and nothing for a run that is fine or still shown live', () => {
    const asked = [history[0]]
    expect(buildItems(asked, null, run('failed', 'Error code: 401'))[1]).toEqual({ kind: 'ended', status: 'failed', reason: 'Error code: 401' })
    expect(buildItems(history, null, run('cancelled', null)).at(-1)).toEqual({ kind: 'ended', status: 'cancelled', reason: '' })
    expect(buildItems(history, null, run('done', null)).some(i => i.kind === 'ended')).toBe(false)
    expect(buildItems(asked, 1, run('failed', 'x')).some(i => i.kind === 'ended')).toBe(false)
  })
})

describe('stackSteps', () => {
  it('stacks the same step in a row, shows the worst state and the total time', () => {
    const step = (seq: number, task: string, status: StepStatus = 'ok', ms?: number): StepView => ({ seq, task, status, attempts: 0, ms })
    const out = stackSteps([step(1, 'sap.read_table', 'ok', 500), step(2, 'sap.read_table', 'error', 1000), step(3, 'sap.wait'), step(4, 'sap.read_table', 'running')])
    expect(out.map(g => [g.task, g.steps.length, g.status, g.ms])).toEqual([['sap.read_table', 2, 'error', 1500], ['sap.wait', 1, 'ok', undefined], ['sap.read_table', 1, 'running', undefined]])
  })

  it('keeps what a step reads, from stored rows and from live events', () => {
    expect(groupSteps([{ seq: 1, kind: 'task', attempt: 0, name: 'sap.read_table', status: 'ok', created_at: '', target: 'PAT03' }])[0].target).toBe('PAT03')
    const items: Item[] = [{ kind: 'tool', id: 't', name: 'wf', input: {}, status: 'running', steps: [] }]
    applyEvent(items, { type: 'tool_step', data: { seq: 1, task: 'sap.read_table', kind: 'task', status: 'running', target: 'PAT08' } })
    expect((items[0] as ToolItem).steps[0].target).toBe('PAT08')
  })
})
