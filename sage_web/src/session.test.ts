import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { loadMe, session } from './session'

const user = { id: 1, username: 'test-user', role: 'user', must_change_password: false }

describe('initial session check', () => {
  const fetchMe = vi.fn<typeof fetch>()

  beforeEach(() => {
    session.user = null
    session.loaded = false
    fetchMe.mockReset()
    vi.useFakeTimers()
    vi.stubGlobal('fetch', fetchMe)
  })

  afterEach(() => {
    vi.useRealTimers()
    vi.unstubAllGlobals()
  })

  it('restores the saved session when the API finishes starting', async () => {
    fetchMe
      .mockResolvedValueOnce(new Response(null, { status: 500 }))
      .mockRejectedValueOnce(new TypeError('Failed to fetch'))
      .mockResolvedValueOnce(Response.json(user))

    const firstCheck = loadMe()
    const secondCheck = loadMe()
    await vi.advanceTimersByTimeAsync(0)
    expect(session.loaded).toBe(false)

    await vi.runAllTimersAsync()
    await Promise.all([firstCheck, secondCheck])
    expect(fetchMe).toHaveBeenCalledTimes(3)
    expect(session.loaded).toBe(true)
    expect(session.user).toEqual(user)
  })

  it('finishes immediately when the saved session is unauthorized', async () => {
    fetchMe.mockResolvedValueOnce(new Response(null, { status: 401 }))

    await loadMe()

    expect(fetchMe).toHaveBeenCalledTimes(1)
    expect(session.loaded).toBe(true)
    expect(session.user).toBeNull()
  })

  it('restores the session even when the API needs more than 30 seconds to start', async () => {
    fetchMe.mockImplementation(async () => new Response(null, { status: 503 }))

    const check = loadMe()
    await vi.advanceTimersByTimeAsync(30_000)
    expect(session.loaded).toBe(false)

    fetchMe.mockResolvedValueOnce(Response.json(user))
    await vi.runAllTimersAsync()
    await check
    expect(session.loaded).toBe(true)
    expect(session.user).toEqual(user)
  })
})
