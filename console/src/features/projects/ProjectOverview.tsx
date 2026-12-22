import { Link, type LinkProps } from '@tanstack/react-router'
import { ErrorMessage } from '@/components/ErrorMessage'
import { Icon, type IconName } from '@/components/Icon'
import { StatusBadge } from '@/components/StatusBadge'
import { Badge } from '@/components/ui/Badge'
import { EmptyState } from '@/components/ui/EmptyState'
import { catalogLink } from '@/features/catalogs/paths'
import type { AttentionItem } from '@/features/projects/attention'
import { cn } from '@/lib/cn'

function Shortcut({
  project,
  to,
  icon,
  label,
  className,
}: {
  project: string
  to: NonNullable<LinkProps['to']>
  icon: IconName
  label: string
  className?: string
}) {
  return (
    <Link
      to={to}
      params={{ project } as never}
      className={cn(
        'flex min-w-0 flex-col gap-2 rounded-lg border border-border bg-surface px-3.5 py-4 font-semibold text-text no-underline transition-colors hover:border-accent hover:no-underline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent',
        className,
      )}
    >
      <Icon name={icon} size={20} className="text-accent" />
      {label}
    </Link>
  )
}

/** The pages people open most, the SQL editor widest. */
export function OverviewShortcuts({ project }: { project: string }) {
  return (
    <nav aria-label="Shortcuts" className="grid grid-cols-2 gap-3 sm:grid-cols-[2fr_1fr_1fr]">
      <Shortcut
        project={project}
        to="/p/$project/sql"
        icon="query"
        label="Open SQL editor"
        className="max-sm:col-span-2"
      />
      <Shortcut project={project} to="/p/$project/workspace" icon="workspace" label="Workspace" />
      <Shortcut project={project} to="/p/$project/runs" icon="runs" label="Runs" />
    </nav>
  )
}

function AttentionLink({ project, item }: { project: string; item: AttentionItem }) {
  switch (item.kind) {
    case 'catalog':
      return <Link {...catalogLink(project, item.slug)}>{item.slug}</Link>
    case 'ingestion':
      return (
        <Link to="/p/$project/ingestions/$ingestion" params={{ project, ingestion: item.slug }}>
          {item.slug}
        </Link>
      )
    case 'transformation':
      return (
        <Link
          to="/p/$project/transformations/$transformation"
          params={{ project, transformation: item.slug }}
        >
          {item.slug}
        </Link>
      )
  }
}

function AttentionList({ project, items }: { project: string; items: AttentionItem[] }) {
  return (
    <ul className="m-0 list-none divide-y divide-border rounded-lg border border-border bg-surface px-4 py-1">
      {items.map((item) => (
        <li
          key={`${item.kind}/${item.slug}/${item.status}/${item.reason}`}
          className="flex items-center justify-between gap-3 py-2"
        >
          <div className="flex min-w-0 flex-col [overflow-wrap:anywhere]">
            <span>
              <AttentionLink project={project} item={item} />
            </span>
            <span className="text-sm text-muted">{item.reason}</span>
          </div>
          {item.status === 'failed' ? (
            <StatusBadge status="failed" />
          ) : (
            <Badge tone="warn">{item.status}</Badge>
          )}
        </li>
      ))}
    </ul>
  )
}

/** What a person should look at, each linking to its page. It says that nothing does only once
 * all of it was read: not while `isPending`, nor after an `error`. */
export function NeedsAttention({
  project,
  items,
  isPending,
  error,
}: {
  project: string
  items: AttentionItem[]
  isPending: boolean
  error: unknown
}) {
  return (
    <section aria-labelledby="needs-attention" className="flex flex-col gap-3">
      <h2 id="needs-attention" className="m-0">
        Needs attention
      </h2>
      <ErrorMessage error={error} />
      {items.length > 0 ? (
        <AttentionList project={project} items={items} />
      ) : isPending ? (
        <p className="m-0 text-muted">Loading…</p>
      ) : (
        !error && <EmptyState title="Nothing needs attention" className="mb-0" />
      )}
    </section>
  )
}
