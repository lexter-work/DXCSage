import { describe, expect, it } from 'vitest'
import { createSSRApp, h } from 'vue'
import { renderToString } from 'vue/server-renderer'
import AgentForm from './AgentForm.vue'

const draft = { id: 1, name: 'Reviewer', provider: 'anthropic', model: 'gone-model', instructions: '', max_tokens: null }

describe('AgentForm', () => {
  it('offers the listed models and flags a model that left the list', async () => {
    const html = await renderToString(createSSRApp({ render: () => h(AgentForm, { modelValue: { ...draft }, models: { anthropic: ['claude-opus-5-5'] } }) }))
    expect(html).toContain('claude-opus-5-5')
    expect(html).toContain('no longer in the model list')
  })
})
