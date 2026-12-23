import { Toast } from '@base-ui/react/toast'
import type { ReactNode } from 'react'
import { Icon } from '@/components/Icon'
import { Button } from '@/components/ui/Button'
import { TONES, type Tone } from '@/components/ui/tones'
import { cn } from '@/lib/cn'
import { toast, type Toasts, type ToastType } from '@/lib/toast'

const TONE_OF: Record<ToastType, Tone> = { ok: 'ok', info: 'info', error: 'fail' }

/** Shows the toasts added to `toasts`, at most three, in the bottom-right corner of the screen. */
export function ToastProvider({
  toasts = toast,
  children,
}: {
  toasts?: Toasts
  children: ReactNode
}) {
  return (
    <Toast.Provider toastManager={toasts.manager} limit={3}>
      {children}
      <Toast.Portal>
        <Toast.Viewport className="fixed inset-x-4 bottom-4 z-50 ml-auto flex max-w-sm flex-col gap-2 outline-none">
          <ToastList />
        </Toast.Viewport>
      </Toast.Portal>
    </Toast.Provider>
  )
}

function ToastList() {
  const { toasts } = Toast.useToastManager()

  return toasts.map((item) => {
    const type = item.type as ToastType
    const { box, icon, mark } = TONES[TONE_OF[type]]
    return (
      <Toast.Root
        key={item.id}
        toast={item}
        // No swiping: it would move the toast, and keep its text from being selected.
        swipeDirection={[]}
        // Base UI announces an error in an alert of its own and hides the toast from screen
        // readers. Keep the toast reachable, and only stop it from being announced again.
        aria-hidden={undefined}
        aria-live={type === 'error' ? 'off' : undefined}
        className={cn(
          'flex items-start gap-2.5 rounded-md p-4 text-text shadow-lg transition-opacity focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent data-[ending-style]:opacity-0 data-[limited]:hidden data-[starting-style]:opacity-0',
          box,
        )}
      >
        <Icon name={icon} className={cn('mt-[3px]', mark)} />
        {/* A link takes the text color: the accent is too faint on the info background. */}
        <Toast.Content className="inline-links min-w-0 flex-1 wrap-anywhere [&_a]:text-text">
          <Toast.Title render={<p />} className={cn(item.description && 'mb-1 font-semibold')} />
          <Toast.Description />
        </Toast.Content>
        <Toast.Close
          aria-label="Dismiss"
          aria-hidden={undefined}
          render={<Button type="button" variant="quiet" size="sm" iconOnly />}
          className="-my-0.5 -mr-1 border-transparent"
        >
          <Icon name="close" />
        </Toast.Close>
      </Toast.Root>
    )
  })
}
