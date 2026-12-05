import { describe, expect, it, vi } from 'vitest'
import { createSSRApp } from 'vue'
import { renderToString } from 'vue/server-renderer'

describe('Chat page', () => {
  it('sets up and renders: setup code that runs at once only uses what is already declared', async () => {
    vi.stubGlobal('window', { matchMedia: () => ({ matches: false }) })
    vi.stubGlobal('localStorage', { getItem: () => null, setItem: () => {} })
    const { default: Chat } = await import('./Chat.vue')
    const errors: unknown[] = []
    const app = createSSRApp(Chat)
    app.config.errorHandler = e => { errors.push(e) }
    app.config.warnHandler = () => {}
    const html = await renderToString(app)
    expect(errors).toEqual([])
    expect(html).toContain('Choose a chat')
    vi.unstubAllGlobals()
  })
})
