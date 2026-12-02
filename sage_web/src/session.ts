import { reactive } from 'vue'
import { ApiError, get } from './api'

export interface Me { id: number; username: string; role: string; must_change_password: boolean }
export const session = reactive<{ user: Me | null; loaded: boolean }>({ user: null, loaded: false })

let pendingCheck: Promise<void> | undefined

async function fetchUser(): Promise<Me | null> {
  const restoring = !session.loaded
  for (let delay = 250; ; delay = Math.min(delay * 2, 5000)) {
    const signal = restoring ? AbortSignal.timeout(5000) : undefined
    try {
      return await get<Me>('api/auth/me', { cache: 'no-store', signal })
    } catch (error) {
      // A startup outage does not invalidate the saved session.
      const retryable = error instanceof ApiError ? error.status >= 500 : error instanceof TypeError || signal?.aborted
      if (!restoring || !retryable) return null
      await new Promise<void>(resolve => setTimeout(resolve, delay))
    }
  }
}

export function loadMe(): Promise<void> {
  pendingCheck ??= fetchUser().then(user => {
    session.user = user
    session.loaded = true
  }).finally(() => {
    pendingCheck = undefined
  })
  return pendingCheck
}
