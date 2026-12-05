import { describe, expect, it } from 'vitest'
import { filterRows, toTsv } from './results'

describe('result tables', () => {
  const rows = [['GBX01HR5', 'UNINSTALLABLE', 100], ['ST-PI', 'NOT UNINSTALLABLE', 0]]

  it('filters rows on any cell, whatever the case', () => {
    expect(filterRows(rows, ' not ')).toEqual([rows[1]])
    expect(filterRows(rows, '')).toBe(rows)
  })

  it('copies as tab separated text that a spreadsheet does not read as a formula', () => {
    expect(toTsv(['A', 'B'], [['=1+1', 'x\ty\nz'], ['-5', -5]])).toBe("A\tB\n'=1+1\tx y z\n-5\t-5")
  })
})
