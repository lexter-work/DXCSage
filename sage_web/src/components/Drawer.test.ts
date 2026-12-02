import { describe, expect, it } from 'vitest'
import { createSSRApp, h } from 'vue'
import { renderToString, type SSRContext } from 'vue/server-renderer'
import Drawer from './Drawer.vue'

describe('Drawer opening size', () => {
  it.each([
    { mode: 'editable', viewOnly: undefined, fullscreen: false },
    { mode: 'view-only', viewOnly: true, fullscreen: true },
  ])('uses the default size for a $mode drawer', async ({ viewOnly, fullscreen }) => {
    const context: SSRContext = {}
    await renderToString(createSSRApp({
      render: () => h(Drawer, { open: true, title: 'Details', viewOnly }),
    }), context)

    const drawer = context.teleports?.body ?? ''
    const classes = drawer.match(/class="([^"]+)" role="dialog"/)?.[1].split(' ')
    expect(classes).toContain('drawer')
    expect(classes?.includes('fullscreen')).toBe(fullscreen)
    expect(drawer).toContain(`aria-label="${fullscreen ? 'Exit' : 'Enter'} fullscreen"`)
  })
})
