import { Link, type LinkProps } from '@tanstack/react-router'
import { Fragment } from 'react'
import { cn } from '@/lib/cn'

export interface BreadcrumbItem {
  label: string
  /** Where the item leads; the last item is the current page and never a link. */
  to?: LinkProps['to']
  params?: Record<string, string>
}

/** Where the page sits: a `nav` with an ordered list, the current page last. */
export function Breadcrumb({
  items,
  label = 'Breadcrumb',
  mono = false,
  className,
}: {
  items: BreadcrumbItem[]
  /** The `nav`'s name; another than "Breadcrumb" where a page has two, such as "File path". */
  label?: string
  /** Code font, for paths of files and catalog objects. */
  mono?: boolean
  className?: string
}) {
  return (
    <nav aria-label={label} className={cn('min-w-0 text-sm text-muted', mono && 'font-mono', className)}>
      <ol className="m-0 flex list-none flex-wrap items-center gap-x-1.5 p-0">
        {items.map((item, index) => {
          const last = index === items.length - 1
          return (
            <Fragment key={`${index}-${item.label}`}>
              <li className={cn('min-w-0 truncate', last && 'font-medium text-text')}>
                {last || !item.to ? (
                  <span aria-current={last ? 'page' : undefined}>{item.label}</span>
                ) : (
                  <Link
                    to={item.to}
                    params={item.params as never}
                    className="text-muted underline-offset-2 hover:text-text"
                  >
                    {item.label}
                  </Link>
                )}
              </li>
              {!last && (
                <li aria-hidden="true" className="select-none">
                  /
                </li>
              )}
            </Fragment>
          )
        })}
      </ol>
    </nav>
  )
}
