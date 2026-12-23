import type { Job, Run } from '@/api/client'
import { AsideSection } from '@/components/templates/DetailPage'
import { Properties, Property } from '@/components/ui/Properties'
import { describeRetries, nextRunAt } from '@/features/jobs/jobs'
import { LastRun } from '@/features/runs/LastRun'
import { RunAsLink } from '@/features/service-accounts/RunAs'
import { formatDateTime } from '@/lib/format'

/** The bar beside a job's overview: how its runs go, and what is known about it. */
export function JobAside({
  project,
  job,
  latestRun,
}: {
  project: string
  job: Job
  latestRun: Run | undefined
}) {
  const { script } = job
  return (
    <>
      <AsideSection title="Status">
        <Properties>
          <LastRun project={project} run={latestRun} />
          <Property label="Next run">{nextRunText(job)}</Property>
          <Property label="Tries again">{describeRetries(job)}</Property>
        </Properties>
      </AsideSection>
      <AsideSection title="About">
        <Properties>
          {script && (
            <>
              <Property label="Runs as">
                <RunAsLink project={project} account={script.run_as} />
              </Property>
              <Property label="Default catalog / namespace">
                {script.catalog ? `${script.catalog} / ${script.namespace}` : 'None'}
              </Property>
            </>
          )}
          <Property label="Created">{formatDateTime(job.created_at)}</Property>
          <Property label="Updated">{formatDateTime(job.updated_at)}</Property>
        </Properties>
      </AsideSection>
    </>
  )
}

function nextRunText(job: Job): string {
  const next = nextRunAt(job)
  if (next) {
    return formatDateTime(next)
  }
  if (!job.enabled || job.triggers.length === 0) {
    return 'None scheduled'
  }
  return job.triggers.some(({ kind }) => kind === 'schedule')
    ? 'Not worked out yet'
    : 'After another run'
}
