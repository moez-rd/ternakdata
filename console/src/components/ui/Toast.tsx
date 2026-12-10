import { Toast } from '@base-ui/react/toast'
import type { ReactNode } from 'react'
import { cn } from '@/lib/cn'
import { toast } from '@/lib/toast'
import { Icon } from '@/components/Icon'

/** Renders the global Base UI toast viewport at the bottom-right of the screen. */
export function ToastProvider({ children }: { children: ReactNode }) {
  return (
    <Toast.Provider toastManager={toast} timeout={3500}>
      {children}
      <Toast.Portal>
        <Toast.Viewport className="fixed right-4 bottom-4 z-50 flex w-full max-w-sm flex-col gap-2 outline-none">
          <ToastList />
        </Toast.Viewport>
      </Toast.Portal>
    </Toast.Provider>
  )
}

function ToastList() {
  const { toasts } = Toast.useToastManager()

  return toasts.map((item) => {
    const isError = item.type === 'error'
    return (
      <Toast.Root
        key={item.id}
        toast={item}
        className={cn(
          'flex items-start justify-between gap-3 rounded-lg border bg-surface px-4 py-3 text-sm text-text shadow-lg transition-all data-[ending-style]:opacity-0 data-[starting-style]:translate-y-2 data-[starting-style]:opacity-0',
          isError ? 'border-danger' : 'border-border',
        )}
      >
        <div className="flex min-w-0 items-start gap-2.5">
          <Icon
            name={isError ? 'error' : 'check'}
            className={cn('mt-0.5', isError ? 'text-danger' : 'text-ok')}
          />
          <Toast.Content className="min-w-0">
            {item.title && <Toast.Title className="font-semibold text-text" />}
            {item.description && (
              <Toast.Description className="mt-0.5 text-muted" />
            )}
          </Toast.Content>
        </div>
        <Toast.Close
          aria-label="Dismiss"
          className="rounded p-0.5 text-muted transition-colors hover:bg-bg hover:text-text focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent"
        >
          <Icon name="close" />
        </Toast.Close>
      </Toast.Root>
    )
  })
}
