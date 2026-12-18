import { useQuery, useSuspenseQuery } from '@tanstack/react-query'
import { createFileRoute, Link, useNavigate } from '@tanstack/react-router'
import { meQuery } from '@/api/me'
import { ErrorMessage } from '@/components/ErrorMessage'
import { Icon } from '@/components/Icon'
import { StatusBadge } from '@/components/StatusBadge'
import { TemplateHeader } from '@/components/templates/TemplateHeader'
import { Banner } from '@/components/ui/Banner'
import { Button } from '@/components/ui/Button'
import { catalogsQuery } from '@/features/catalogs/api'
import { connectionsQuery } from '@/features/connections/api'
import { ingestionsQuery } from '@/features/ingestions/api'
import { jobsQuery } from '@/features/jobs/api'
import { projectQuery, useRetryProject } from '@/features/projects/api'
import { LatestRuns, OverviewCounts } from '@/features/projects/ProjectOverview'
import { projectRunsQuery } from '@/features/runs/api'
import { NoOrchestrator } from '@/features/runs/NoOrchestrator'
import { sharesQuery } from '@/features/sharing/api'
import { transformationsQuery } from '@/features/transformations/api'
import { createdSearch } from '@/lib/created'
import { buttonStyles } from '@/lib/styles'

export const Route = createFileRoute('/p/$project/')({
  staticData: { template: true },
  validateSearch: createdSearch,
  component: ProjectOverview,
})

function ProjectOverview() {
  const { project: slug } = Route.useParams()
  const { created } = Route.useSearch()
  const navigate = useNavigate()
  const { data: project } = useSuspenseQuery(projectQuery(slug))
  const { data: me } = useSuspenseQuery(meQuery())
  const retry = useRetryProject(slug)

  const catalogs = useQuery(catalogsQuery(slug))
  const connections = useQuery(connectionsQuery(slug))
  const ingestions = useQuery(ingestionsQuery(slug))
  const transformations = useQuery(transformationsQuery(slug))
  const jobs = useQuery(jobsQuery(slug))
  const shares = useQuery(sharesQuery(slug))
  const runs = useQuery(projectRunsQuery(slug))

  return (
    <div className="flex flex-col gap-6 px-8 pt-6 pb-12 max-md:px-4">
      <TemplateHeader
        breadcrumb={[{ label: 'Projects', to: '/projects' }, { label: project.display_name }]}
        title={project.display_name}
        badge={<StatusBadge status={project.status} />}
        summary={<code>{project.slug}</code>}
        actions={
          <Link to="/p/$project/sql" params={{ project: slug }} className={buttonStyles()}>
            <Icon name="query" />
            Open SQL editor
          </Link>
        }
      />
      {created && (
        <Banner
          tone="ok"
          role="status"
          className="mb-0"
          onDismiss={() => void navigate({ to: '.', search: {}, replace: true })}
        >
          Created project <strong>{project.display_name}</strong>.
        </Banner>
      )}
      {project.status !== 'active' && (
        <Banner
          tone={project.status === 'failed' ? 'fail' : 'info'}
          role="status"
          className="mb-0"
          title={
            project.status === 'failed' ? 'Project provisioning failed' : 'Project is provisioning'
          }
        >
          <p className="m-0">
            This project is not ready on the catalog server.
            {project.status_message && <> Last error: {project.status_message}</>}
          </p>
          {me.is_platform_admin && (
            <div className="mt-2">
              <Button type="button" disabled={retry.isPending} onClick={() => retry.mutate()}>
                {retry.isPending ? 'Retrying…' : 'Retry provisioning'}
              </Button>
              <ErrorMessage error={retry.error} />
            </div>
          )}
        </Banner>
      )}
      <NoOrchestrator when className="mb-0" />
      <OverviewCounts
        project={slug}
        counts={{
          catalogs: catalogs.data?.length,
          connections: connections.data?.length,
          ingestions: ingestions.data?.length,
          transformations: transformations.data?.length,
          jobs: jobs.data?.length,
          shares: shares.data?.length,
        }}
      />
      <LatestRuns
        project={slug}
        runs={runs.data}
        isPending={runs.isPending}
        error={runs.error}
      />
    </div>
  )
}
