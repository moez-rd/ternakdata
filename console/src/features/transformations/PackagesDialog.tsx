import { useQuery } from '@tanstack/react-query'
import type { ReactNode } from 'react'
import { ErrorMessage } from '@/components/ErrorMessage'
import { StatusBadge } from '@/components/StatusBadge'
import { Banner } from '@/components/ui/Banner'
import { Details } from '@/components/ui/Details'
import { Dialog, DialogContent } from '@/components/ui/Dialog'
import { installing, transformationVersionQuery } from '@/features/transformations/api'
import { formatDateTime } from '@/lib/format'

/**
 * The packages of one version: what its requirements.txt resolved to (the lockfile), and
 * the log of their installation, which follows the build while it runs.
 */
export function PackagesDialog({
  project,
  slug,
  number,
  onClose,
}: {
  project: string
  slug: string
  /** The version shown; null when the dialog is closed. */
  number: number | null
  onClose: () => void
}) {
  return (
    <Dialog open={number !== null} onOpenChange={(open) => !open && onClose()}>
      {number !== null && (
        <DialogContent
          title={`Packages of version ${number}`}
          description="Installed from its requirements.txt, wheels only. Its runs get them read-only."
          className="w-[min(56rem,calc(100vw-2rem))]"
        >
          <Packages project={project} slug={slug} number={number} />
        </DialogContent>
      )}
    </Dialog>
  )
}

function Packages({ project, slug, number }: { project: string; slug: string; number: number }) {
  const version = useQuery(transformationVersionQuery(project, slug, number))
  if (version.error) {
    return <ErrorMessage error={version.error} />
  }
  if (!version.data) {
    return <p className="m-0 text-muted">Loading…</p>
  }
  const environment = version.data.environment
  if (!environment) {
    return <p className="m-0">This version has no requirements.txt naming a package.</p>
  }
  return (
    <div className="flex flex-col gap-4">
      {environment.status === 'failed' && (
        <Banner tone="fail" className="mb-0" title="The packages could not be installed">
          {environment.error} Runs of this version cannot start. Publish again to install them
          again.
        </Banner>
      )}
      <Details>
        <dt>Status</dt>
        <dd>
          <StatusBadge status={environment.status} />
        </dd>
        {environment.started_at && (
          <>
            <dt>Started</dt>
            <dd className="tabular-nums">{formatDateTime(environment.started_at)}</dd>
          </>
        )}
        {environment.finished_at && (
          <>
            <dt>Finished</dt>
            <dd className="tabular-nums">{formatDateTime(environment.finished_at)}</dd>
          </>
        )}
      </Details>
      <Text title="Lockfile">{environment.lockfile}</Text>
      <Text title="Build log">
        {environment.log ||
          (installing(environment) ? 'Waiting for the build to start…' : 'The build wrote nothing.')}
      </Text>
    </div>
  )
}

function Text({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section aria-label={title}>
      <h3 className="m-0 mb-1 text-sm font-semibold">{title}</h3>
      <pre
        // Scrolls: reachable from the keyboard.
        tabIndex={0}
        className="m-0 max-h-64 overflow-auto rounded-md border border-border bg-code-bg p-3 font-mono text-xs leading-relaxed whitespace-pre">
        {children}
      </pre>
    </section>
  )
}
