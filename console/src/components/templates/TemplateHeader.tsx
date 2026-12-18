import type { ReactNode } from 'react'
import { Breadcrumb, type BreadcrumbItem } from '@/components/ui/Breadcrumb'

/**
 * The top of a List, Detail or Form page: where it sits, its title with what belongs beside
 * it (a status badge), and its actions. No generic description goes under the title; `summary`
 * is for the object's own data, such as what an ingestion copies.
 */
export function TemplateHeader({
  breadcrumb,
  title,
  badge,
  actions,
  summary,
}: {
  breadcrumb: BreadcrumbItem[]
  title: ReactNode
  badge?: ReactNode
  actions?: ReactNode
  summary?: ReactNode
}) {
  return (
    <div className="flex flex-col gap-1">
      <Breadcrumb items={breadcrumb} />
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex min-w-0 items-center gap-2.5">
          <h1 className="m-0 truncate">{title}</h1>
          {badge}
        </div>
        {actions && <div className="flex items-center gap-2">{actions}</div>}
      </div>
      {/* A link inside a sentence is underlined, so it does not rely on color alone. */}
      {summary && <div className="text-muted [&_a]:underline">{summary}</div>}
    </div>
  )
}
