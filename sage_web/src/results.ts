export type Tone = 'good' | 'warn' | 'bad' | null
export type Cell = string | number
export interface ResultTable { name: string; headers: string[]; rows: Cell[][]; tones: Record<string, Tone[]> }
export interface ResultView {
  facts: { label: string; value: Cell; tone: Tone }[]
  notes: { title: string; items: string[]; tone: string | null }[]
  tables: ResultTable[]
  texts: { name: string; title: string; text: string }[]
}

export function filterRows<T extends Cell[]>(rows: T[], query: string): T[] {
  const q = query.trim().toLowerCase()
  return q ? rows.filter(r => r.some(c => String(c).toLowerCase().includes(q))) : rows
}

// a pasted text that starts like a formula would run in a spreadsheet; a plain negative number is not one
const safe = (c: Cell) => String(c).replace(/[\t\r\n]+/g, ' ').replace(/^(?=[=+@]|-(?!\d+(\.\d+)?$))/, "'")

export const toTsv = (headers: string[], rows: Cell[][]) => [headers, ...rows].map(r => r.map(safe).join('\t')).join('\n')
