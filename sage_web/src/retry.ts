import { listArgument, quoted, type Command } from './commands'
import type { Item } from './messages'

export type Retry =
  | { do: 'command'; command: { workflow: string; params: Record<string, unknown> } }
  | { do: 'text' | 'confirm'; text: string }
  | { do: 'draft'; text: string; hint: string }

// a command the server only accepts with confirmed=true changes SAP
const changesSap = (name: string, registry: Command[]) => !!registry.find(c => c.name === name)?.input_fields.some(f => f.name === 'confirmed')

export function commandText(name: string, params: Record<string, unknown>) {
  const given = Object.entries(params).filter(([, v]) => v != null && !(Array.isArray(v) && !v.length))
  return [`/${name}`, ...given.map(([k, v]) => `${k}=${typeof v === 'object' ? listArgument(JSON.stringify(v)) : quoted(String(v))}`)].join(' ')
}

/** How to do a request or slash command again. Nothing that writes runs again from one click. */
export function planRetry(item: Item, items: Item[], registry: Command[]): Retry | null {
  if (item.kind === 'user') {
    const changed = item.runId != null && items.some(i => i.kind === 'tool' && !i.command && i.runId === item.runId && changesSap(i.name, registry))
    return { do: changed ? 'confirm' : 'text', text: item.text }
  }
  if (item.kind !== 'tool' || !item.command) return null
  const params: Record<string, unknown> = item.input ?? {}
  if (changesSap(item.name, registry))
    return { do: 'draft', text: commandText(item.name, params), hint: 'To submit the change again, add confirmed=true and send.' }
  if (item.name === 'sap_record_policy_review')
    return { do: 'draft', text: commandText(item.name, params), hint: 'Check the review, then send.' }
  return { do: 'command', command: { workflow: item.name, params } }
}
