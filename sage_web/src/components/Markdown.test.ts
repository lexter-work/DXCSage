import { describe, expect, it } from 'vitest'
import { markdown } from '../markdown'

describe('markdown', () => {
  it('renders headings, bold and tables', () => {
    const html = markdown('## Findings\n\n**High**\n\n| A | B |\n|---|---|\n| 1 | 2 |')
    expect(html).toContain('<h2>Findings</h2>')
    expect(html).toContain('<strong>High</strong>')
    expect(html).toContain('<td>2</td>')
  })

  it('never lets answer text add HTML, scripts or a request to another address', () => {
    const html = markdown('<img src=x onerror=alert(1)> ![a](https://evil.example/?d=1) [b](javascript:alert(1)) [c](https://help.sap.com)')
    expect(html).not.toContain('<img')
    expect(html).not.toContain('href="javascript')
    expect(html).toContain('<a href="https://help.sap.com" target="_blank" rel="noopener noreferrer">c</a>')
  })
})
