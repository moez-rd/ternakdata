import { useQuery } from '@tanstack/react-query'
import { Link } from '@tanstack/react-router'
import type { Ingestion, Run } from '@/api/client'
import { StatusBadge } from '@/components/StatusBadge'
import { AsideSection } from '@/components/templates/DetailPage'
import { Properties, Property } from '@/components/ui/Properties'
import { jobsQuery } from '@/features/jobs/api'
import { describeTrigger, nextRunAt } from '@/features/jobs/jobs'
import { runDuration } from '@/features/runs/runs'
import { formatDateTime, formatRelativeTime } from '@/lib/format'

/** The bar beside an ingestion's overview: how its runs go, and its dates. */
export function IngestionAside({
  project,
  ingestion,
  latestRun,
}: {
  project: string
  ingestion: Ingestion
  latestRun: Run | undefined
}) {
  const { data: all = [] } = useQuery(jobsQuery(project))
  const jobs = all.filter(
    ({ target }) => target.kind === 'ingestion' && target.id === ingestion.id,
  )
  const next = jobs
    .flatMap((job) => {
      const at = nextRunAt(job)
      return at ? [{ at, job }] : []
    })
    .sort((a, b) => a.at.localeCompare(b.at))[0]
  const schedule = next?.job.triggers.find((trigger) => trigger.next_run_at === next.at)
  const took = latestRun && runDuration(latestRun)

  return (
    <>
      <AsideSection title="Status">
        <Properties>
          <Property label="Last run" note={took && `Took ${took}`}>
            {latestRun ? (
              <span className="flex flex-wrap items-center gap-2">
                <StatusBadge status={latestRun.status} />
                <Link
                  to="/p/$project/runs/$run"
                  params={{ project, run: latestRun.id }}
                  title={formatDateTime(latestRun.created_at)}
                >
                  {formatRelativeTime(latestRun.created_at)}
                </Link>
              </span>
            ) : (
              'Not run yet'
            )}
          </Property>
          <Property label="Next run" note={schedule && describeTrigger(schedule)}>
            {next ? formatDateTime(next.at) : 'None scheduled'}
          </Property>
          <Property label={jobs.length > 1 ? 'Jobs' : 'Job'}>
            {jobs.length === 0
              ? 'None'
              : jobs.map((job) => (
                  <div key={job.id}>
                    <Link to="/p/$project/jobs/$job" params={{ project, job: job.id }}>
                      {job.display_name}
                    </Link>
                    <div className="text-sm text-muted">{job.enabled ? 'enabled' : 'disabled'}</div>
                  </div>
                ))}
          </Property>
          {ingestion.source.kind === 'python' && (
            <Property label="Published version">{ingestion.published_version ?? 'None yet'}</Property>
          )}
        </Properties>
      </AsideSection>
      <AsideSection title="About">
        <Properties>
          <Property label="Created">{formatDateTime(ingestion.created_at)}</Property>
          <Property label="Updated">{formatDateTime(ingestion.updated_at)}</Property>
        </Properties>
      </AsideSection>
    </>
  )
}
