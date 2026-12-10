import type { ReactNode } from 'react'
import { Icon } from '@/components/Icon'

/** A page's title, with the way back above it and the page's main action beside it. */
export function PageHeader({
  title,
  back,
  action,
}: {
  title: ReactNode
  back?: ReactNode
  action?: ReactNode
}) {
  return (
    <header className="mb-2 flex flex-wrap items-end justify-between gap-x-4 gap-y-2">
      <div>
        {back && (
          <p className="mb-1 flex items-center gap-1.5 text-muted">
            <Icon name="back" />
            {back}
          </p>
        )}
        <h1 className="m-0">{title}</h1>
      </div>
      {action}
    </header>
  )
}
