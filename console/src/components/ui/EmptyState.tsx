import type { ReactNode } from 'react'
import { cn } from '@/lib/cn'

/**
 * Stands in for a list or area that has nothing yet: a heading naming the absence ("No
 * connections"), an optional sentence on why or what comes next, and an optional action,
 * usually a quiet button with the same label as the page's create button. Not for errors.
 */
export function EmptyState({
  title,
  action,
  className,
  children,
}: {
  title: ReactNode
  action?: ReactNode
  className?: string
  children?: ReactNode
}) {
  return (
    <div
      className={cn(
        'mb-4 flex flex-col items-center rounded-lg border border-dashed border-border px-6 py-10 text-center',
        className,
      )}
    >
      <p className="m-0 font-semibold text-text">{title}</p>
      {children && <p className="mt-1 mb-0 max-w-md text-sm text-muted">{children}</p>}
      {action && <div className="mt-4">{action}</div>}
    </div>
  )
}
