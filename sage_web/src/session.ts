import { reactive } from 'vue'
import { ApiError, get } from './api'

export interface Me { id: number; username: string; role: string; must_change_password: boolean }
export const session = reactive<{ user: Me | null; loaded: boolean }>({ user: null, loaded: false })

const startupRetryDelays = [250, 500, 1000, 2000, 4000, 8000]
let pendingCheck: Promise<void> | undefined

async function fetchUser(): Promise<Me | null> {
  for (let attempt = 0; ; attempt++) {
    try {
      return await get<Me>('api/auth/me')
    } catch (error) {
      // The web server can accept requests before the API is ready.
      const delay = session.loaded ? undefined : startupRetryDelays[attempt]
      const retryable = error instanceof TypeError || (error instanceof ApiError && error.status >= 500)
      if (delay === undefined || !retryable) return null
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
