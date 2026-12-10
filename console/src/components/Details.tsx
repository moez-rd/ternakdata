import type { HTMLAttributes, ReactNode } from 'react'
import { cn } from '../lib/cn'

/** Two-column key/value metadata list; long values wrap instead of widening the page. */
export function Details({
  className,
  children,
  ...props
}: HTMLAttributes<HTMLDListElement> & { children: ReactNode }) {
  return (
    <dl
      className={cn(
        'm-0 grid grid-cols-[max-content_1fr] gap-x-6 gap-y-1.5 [&_dd]:m-0 [&_dd]:min-w-0 [&_dd]:wrap-anywhere [&_dt]:text-muted',
        className,
      )}
      {...props}
    >
      {children}
    </dl>
  )
}
