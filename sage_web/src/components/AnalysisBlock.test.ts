import { describe, expect, it } from 'vitest'
import { createSSRApp, h } from 'vue'
import { renderToString } from 'vue/server-renderer'
import AnalysisBlock from './AnalysisBlock.vue'

const base = { agent: 'Reviewer', model: 'claude-opus-5-5', text: '', error: '', since: null }
const render = (analysis: object) => renderToString(createSSRApp({ render: () => h(AnalysisBlock, { analysis: { ...base, ...analysis } as any }) }))

describe('AnalysisBlock', () => {
  it('renders findings as text only, with the AI label', async () => {
    const html = await render({ status: 'done', text: '<img src=x onerror=alert(1)>' })
    expect(html).toContain('&lt;img')
    expect(html).not.toContain('<img')
    expect(html).toContain('AI-generated')
  })
  it.each([
    [{ status: 'running' }, 'Analyzing'],
    [{ status: 'failed', error: 'no API key' }, 'no API key'],
    [{ status: 'interrupted', error: 'Cancelled.' }, 'interrupted'],
    [{ status: 'unchanged', text: 'same', since: '2026-12-05T10:00:00+00:00' }, 'Unchanged since'],
  ])('shows state %o', async (analysis, words) => {
    expect(await render(analysis)).toContain(words)
  })
})
