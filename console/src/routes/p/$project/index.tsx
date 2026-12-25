import { useQueries, useQuery, useSuspenseQuery } from '@tanstack/react-query'
import { createFileRoute, useNavigate } from '@tanstack/react-router'
import { meQuery } from '@/api/me'
import { ErrorMessage } from '@/components/ErrorMessage'
import { Banner } from '@/components/ui/Banner'
import { Button } from '@/components/ui/Button'
import { BackupWarnings } from '@/features/backups/BackupWarnings'
import { catalogsQuery } from '@/features/catalogs/api'
import { ingestionsQuery } from '@/features/ingestions/api'
import { jobsQuery } from '@/features/jobs/api'
import { projectQuery, useRetryProject } from '@/features/projects/api'
import { attentionItems, workspaceOwners } from '@/features/projects/attention'
import { NeedsAttention, OverviewShortcuts } from '@/features/projects/ProjectOverview'
import { projectRunsQuery } from '@/features/runs/api'
import { NoOrchestrator } from '@/features/runs/NoOrchestrator'
import { transformationsQuery } from '@/features/transformations/api'
import { changesQuery } from '@/features/versions/api'
import { doneSearch } from '@/lib/done'

export const Route = createFileRoute('/p/$project/')({
  staticData: { template: true },
  validateSearch: doneSearch,
  component: ProjectOverview,
})

function ProjectOverview() {
  const { project: id } = Route.useParams()
  const { created } = Route.useSearch()
  const navigate = useNavigate()
  const { data: project } = useSuspenseQuery(projectQuery(id))
  const { data: me } = useSuspenseQuery(meQuery())
  const retry = useRetryProject(id)

  const catalogs = useQuery(catalogsQuery(id))
  const ingestions = useQuery(ingestionsQuery(id))
  const transformations = useQuery(transformationsQuery(id))
  const jobs = useQuery(jobsQuery(id))
  const runs = useQuery(projectRunsQuery(id))
  const owners = workspaceOwners(
    id,
    transformations.data ?? [],
    ingestions.data ?? [],
    jobs.data ?? [],
  )
  const changes = useQueries({ queries: owners.map(({ owner }) => changesQuery(owner)) })

  const items = attentionItems({
    catalogs: catalogs.data ?? [],
    runs: runs.data ?? [],
    targets: owners.map((target, index) => ({ ...target, changes: changes[index].data ?? null })),
  })
  const queries = [catalogs, ingestions, transformations, jobs, runs, ...changes]

  return (
    <div className="mx-auto flex w-full max-w-[49rem] flex-col gap-8 px-8 pt-20 pb-12 max-md:px-4 max-md:pt-6">
      <header className="flex flex-col gap-1">
        {/* Without a login everyone is the same local user, with no name to greet. */}
        <h1 className="m-0">{me.auth_enabled ? `Welcome, ${me.display_name.split(' ')[0]}` : 'Welcome'}</h1>
        <p className="m-0 text-muted">{project.display_name}</p>
      </header>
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
      <BackupWarnings />
      <OverviewShortcuts project={id} />
      <NeedsAttention
        project={id}
        items={items}
        isPending={queries.some((query) => query.isPending)}
        error={queries.find((query) => query.error)?.error}
      />
    </div>
  )
}
