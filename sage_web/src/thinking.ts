import type { Item } from './messages'

export const MODEL = ['Thinking…', 'Reading your request…', 'Choosing what to check…', 'Putting it together…']
export const WORKFLOW = ['Running the workflow…', 'Talking to SAP…', 'Collecting results…']
export const WAITING = ['Waiting for the SAP job…', 'Still waiting, Sage checks again on schedule…']

/** The phrases for what the active run is doing now, read from the newest item. */
export function thinkingPhrases(items: Item[]): string[] {
  const last = items[items.length - 1]
  if (last?.kind !== 'tool') return MODEL
  if (last.status === 'waiting') return WAITING
  return last.status === 'running' || last.command ? WORKFLOW : MODEL
}
