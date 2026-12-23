import { Toast } from '@base-ui/react/toast'
import type { ReactNode } from 'react'

/** ok: done; info: under way, not a result yet; error: went wrong. */
export type ToastType = 'ok' | 'info' | 'error'

export interface ToastMessage {
  /** `ok` when left out. */
  type?: ToastType
  title: ReactNode
  description?: ReactNode
}

/** How long a toast stays, in ms (0: until dismissed), and how urgently it is announced. */
const BEHAVIOR: Record<ToastType, { timeout: number; priority: 'low' | 'high' }> = {
  ok: { timeout: 5000, priority: 'low' },
  info: { timeout: 8000, priority: 'low' },
  error: { timeout: 0, priority: 'high' },
}

export function createToasts() {
  const manager = Toast.createToastManager()
  return {
    manager,
    add: ({ type = 'ok', title, description }: ToastMessage) =>
      manager.add({ type, title, description, ...BEHAVIOR[type] }),
  }
}

export type Toasts = ReturnType<typeof createToasts>

/** The console's toasts, shown by `ToastProvider` at the root route. */
export const toast = createToasts()
