export interface Msg { id: number; run_id: number | null; role: 'user' | 'assistant'; content: string }

export interface Analysis {
  status: 'running' | 'done' | 'unchanged' | 'failed' | 'interrupted'
  text: string; error: string; agent: string; model: string; since: string | null
}

export interface CallDetail {
  id?: number; provider_call_id: string; workflow: string; status: string; started_at: string; ended_at: string | null
  output?: string | null
  analysis?: Analysis | null
  system: { label: string; sid: string; client: string } | null
  steps: { seq: number; kind: string; attempt: number; name: string; status: string; created_at: string; target?: string | null }[]
}
export interface RunDetail {
  run: { id: number; status: string; started_at: string; ended_at: string | null; resume_at: string | null; tokens_in: number; tokens_out: number; error: string | null }
  tool_calls: CallDetail[]
}

export type StepStatus = 'running' | 'waiting' | 'ok' | 'error'
export interface StepView { seq: number; task: string; status: StepStatus; attempts: number; at?: string; ms?: number; target?: string }
export type ToolStatus = 'running' | 'waiting' | 'ok' | 'error' | 'cancelled'
export type ToolItem = {
  kind: 'tool'; id: string; callId?: number; name: string; input: any; output?: string; isError?: boolean
  command?: boolean
  status: ToolStatus; steps: StepView[]; runId?: number; system?: CallDetail['system']; startedAt?: string; endedAt?: string | null
}
export type Item = { kind: 'user'; text: string; runId?: number } | { kind: 'assistant'; text: string }
  | { kind: 'context'; id: number; command: 'clear' | 'compact'; summary: string }
  | { kind: 'ended'; status: 'failed' | 'cancelled'; reason: string } | ToolItem

const ms = (a?: string, b?: string) => (a && b ? Date.parse(b) - Date.parse(a) : undefined)

function displayOutput(workflow: string, output?: string): string | undefined {
  if (workflow !== 'sap_addon_uninstall_guide' || !output?.includes('"work_order"')) return output
  const analysisAt = output.indexOf('\n\nAgent analysis by ')
  const raw = analysisAt < 0 ? output : output.slice(0, analysisAt)
  try {
    const result = JSON.parse(raw)
    if (!Array.isArray(result?.components)) return output
    for (const component of result.components) {
      if (component && typeof component === 'object') delete component.work_order
    }
    return JSON.stringify(result) + (analysisAt < 0 ? '' : output.slice(analysisAt))
  } catch {
    return output
  }
}

/** One view row per workflow step. A polled step (a wait) counts its checks. */
export function groupSteps(rows: CallDetail['steps']): StepView[] {
  const out: StepView[] = [], bySeq = new Map<number, StepView>()
  for (const r of rows) {
    let s = bySeq.get(r.seq)
    if (!s) { s = { seq: r.seq, task: r.name, status: 'running', attempts: 0, at: r.created_at, target: r.target ?? undefined }; bySeq.set(r.seq, s); out.push(s) }
    if (r.kind === 'poll') s.attempts += 1
    s.status = r.status === 'ok' ? 'ok' : r.status === 'error' ? 'error' : 'running'
  }
  for (let i = 0; i < out.length - 1; i++) if (!out[i].attempts) out[i].ms = ms(out[i].at, out[i + 1].at)
  return out
}

export interface StepStack { seq: number; task: string; status: StepStatus; ms?: number; steps: StepView[] }

/** The same step several times in a row is shown as one: it takes the worst state and the total time. */
export function stackSteps(steps: StepView[]): StepStack[] {
  const out: StepStack[] = []
  for (const s of steps) {
    const last = out[out.length - 1]
    if (last?.task === s.task) last.steps.push(s)
    else out.push({ seq: s.seq, task: s.task, status: 'ok', steps: [s] })
  }
  for (const g of out) {
    g.status = (['error', 'waiting', 'running'] as const).find(x => g.steps.some(s => s.status === x)) ?? 'ok'
    const timed = g.steps.filter(s => s.ms !== undefined)
    g.ms = timed.length ? timed.reduce((sum, s) => sum + s.ms!, 0) : undefined
  }
  return out
}

export function buildItems(messages: Msg[], hideRunId: number | null = null, info: Record<number, RunDetail> = {}): Item[] {
  const items: Item[] = [], tools = new Map<string, ToolItem>()
  for (const [index, m] of messages.entries()) {
    const hide = hideRunId !== null && m.run_id === hideRunId && m.role === 'assistant'
    const hideResult = hideRunId !== null && m.run_id === hideRunId
    for (const b of JSON.parse(m.content) as any[]) {
      if (b.type === 'text' && m.role === 'user') items.push({ kind: 'user', text: b.text, runId: m.run_id ?? undefined })
      else if (b.type === 'text' && !hide) items.push({ kind: 'assistant', text: b.text })
      else if (b.type === 'context') items.push({ kind: 'context', id: m.id, command: b.command, summary: b.summary })
      else if ((b.type === 'tool_use' && !hide) || (b.type === 'command' && !hideResult)) {
        const detail = m.run_id != null ? info[m.run_id] : undefined
        const t: ToolItem = { kind: 'tool', id: b.id, name: b.name, input: b.input, status: 'running', steps: [], runId: m.run_id ?? undefined }
        const call = detail?.tool_calls.find(c => c.provider_call_id === b.id)
        if (call) {
          t.callId = call.id; t.system = call.system; t.startedAt = call.started_at; t.endedAt = call.ended_at; t.steps = groupSteps(call.steps)
          if (call.status === 'waiting') {
            t.status = 'waiting'
            const polled = [...t.steps].reverse().find(s => s.attempts)
            if (polled) polled.status = 'waiting'
          }
        }
        if (b.type === 'command') {
          t.command = true
          if (call?.status === 'ok' || call?.status === 'error' || call?.status === 'cancelled') t.status = call.status
          else if (detail?.run.status === 'failed') t.status = 'error'
          else if (detail?.run.status === 'cancelled') t.status = 'cancelled'
          t.isError = t.status === 'error'
          t.output = displayOutput(t.name, call?.output ?? detail?.run.error ?? undefined)
          if (t.status === 'ok') for (const step of t.steps) step.status = 'ok'
        }
        tools.set(b.id, t); items.push(t)
      } else if (b.type === 'tool_result' && !hideResult) {
        const t = tools.get(b.tool_use_id)
        if (t) {
          t.output = displayOutput(t.name, b.content); t.isError = b.is_error; t.status = b.is_error ? 'error' : 'ok'
          for (const s of t.steps) if (s.status !== 'error') s.status = b.is_error && s === t.steps[t.steps.length - 1] ? 'error' : 'ok'
        }
      }
    }
    // after the last message of a run that did not end well, say so: a slash command card already shows it
    const run = m.run_id != null && m.run_id !== hideRunId && messages[index + 1]?.run_id !== m.run_id ? info[m.run_id]?.run : undefined
    if (run && (run.status === 'failed' || run.status === 'cancelled') && !items.some(i => i.kind === 'tool' && i.command && i.runId === m.run_id))
      items.push({ kind: 'ended', status: run.status, reason: run.status === 'failed' ? run.error || 'No reason was recorded.' : '' })
  }
  return items
}

/** Apply one live run event to the item list (mutates; the list is a Vue ref). */
export function applyEvent(items: Item[], ev: { type: string; data: any; ts?: string }): void {
  const open = () => [...items].reverse().find((i): i is ToolItem => i.kind === 'tool' && (i.status === 'running' || i.status === 'waiting'))
  const d = ev.data
  if (ev.type === 'text') {
    const last = items[items.length - 1]
    if (last && last.kind === 'assistant') last.text += d.text
    else items.push({ kind: 'assistant', text: d.text })
  } else if (ev.type === 'tool_start') {
    items.push({ kind: 'tool', id: `live-${items.length}`, name: d.workflow, input: d.input, command: d.command, status: 'running', steps: [], startedAt: ev.ts })
  } else if (ev.type === 'tool_step') {
    const t = open()
    if (!t) return
    t.status = 'running'
    let s = t.steps.find(x => x.seq === d.seq)
    if (!s) {
      // a new step means the previous polled step finished waiting
      for (const p of t.steps) if (p.status === 'waiting') p.status = 'ok'
      s = { seq: d.seq, task: d.task, status: 'running', attempts: 0, at: ev.ts, target: d.target ?? undefined }
      t.steps.push(s)
    }
    if (d.kind === 'poll' && d.status === 'running') s.attempts += 1
    if (d.status === 'error') s.status = 'error'
    else if (d.status === 'ok' && d.kind !== 'poll') { s.status = 'ok'; s.ms = ms(s.at, ev.ts) }
    else s.status = 'running'
  } else if (ev.type === 'waiting') {
    const t = open()
    if (t) { t.status = 'waiting'; const p = [...t.steps].reverse().find(s => s.attempts); if (p) p.status = 'waiting' }
  } else if (ev.type === 'tool_end') {
    const t = open()
    if (t) { t.status = d.status === 'ok' ? 'ok' : 'error'; t.endedAt = ev.ts; for (const s of t.steps) if (s.status !== 'error') s.status = 'ok' }
  }
}
