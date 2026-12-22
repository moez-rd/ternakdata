import type { ReactNode } from 'react'
import { cn } from '@/lib/cn'

/** An object's values, each under its label: in `columns`, or in one column in a side bar. */
export function Properties({
  columns = 1,
  children,
}: {
  columns?: 1 | 2 | 3
  children: ReactNode
}) {
  return (
    <dl
      className={cn(
        'm-0 grid gap-x-6 gap-y-4',
        columns === 2 && 'sm:grid-cols-2',
        columns === 3 && 'sm:grid-cols-[repeat(auto-fit,minmax(7rem,1fr))]',
      )}
    >
      {children}
    </dl>
  )
}

/** One value of `Properties`, with a line of `note` under it. */
export function Property({
  label,
  note,
  children,
}: {
  label: string
  note?: ReactNode
  children: ReactNode
}) {
  return (
    <div className="min-w-0">
      <dt className="text-sm text-muted">{label}</dt>
      <dd className="m-0 mt-0.5 wrap-anywhere">
        {children}
        {note && <div className="text-sm text-muted">{note}</div>}
      </dd>
    </div>
  )
}
