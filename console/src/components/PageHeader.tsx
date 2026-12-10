import type { ReactNode } from 'react'
import { Icon } from './Icon'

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
    <header className="page-head">
      <div>
        {back && (
          <p className="crumbs">
            <Icon name="back" />
            {back}
          </p>
        )}
        <h1>{title}</h1>
      </div>
      {action}
    </header>
  )
}
