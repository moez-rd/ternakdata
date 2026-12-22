import { useQuery, useSuspenseQuery } from '@tanstack/react-query'
import { createFileRoute, Link, notFound, Outlet, useNavigate } from '@tanstack/react-router'
import { useState } from 'react'
import { ApiError, type Ingestion } from '@/api/client'
import { Icon } from '@/components/Icon'
import { StatusBadge } from '@/components/StatusBadge'
import { DetailPage } from '@/components/templates/DetailPage'
import { Checkbox } from '@/components/ui/Checkbox'
import { EmptyState } from '@/components/ui/EmptyState'
import { MenuItem } from '@/components/ui/Menu'
import { connectorsQuery, useSourceConnector, volumeSourceQuery } from '@/features/connections/api'
import { IngestionFrom } from '@/features/ingestions/IngestionFrom'
import {
  ingestionQuery,
  runsQuery,
  useDeleteIngestion,
  useStartRun,
} from '@/features/ingestions/api'
import { FullRefreshNotice } from '@/features/ingestions/FullRefreshNotice'
import { IngestionTarget } from '@/features/ingestions/IngestionTarget'
import { useCanManageProject } from '@/features/projects/api'
import { useProjectCrumb } from '@/features/projects/useProjectCrumb'
import { TargetRunActions, TargetRunBanners } from '@/features/versions/TargetRunControls'
import { usePublishedTarget } from '@/features/versions/usePublishedTarget'
import { createdSearch } from '@/lib/created'

export const Route = createFileRoute('/p/$project/ingestions/$ingestion')({
  staticData: { template: true },
  validateSearch: createdSearch,
  loader: async ({ context, params }) => {
    try {
      await Promise.all([
        context.queryClient.ensureQueryData(ingestionQuery(params.project, params.ingestion)),
        context.queryClient.ensureQueryData(connectorsQuery),
        context.queryClient.ensureQueryData(volumeSourceQuery),
      ])
    } catch (error) {
      if (error instanceof ApiError && error.status === 404) {
        throw notFound()
      }
      throw error
    }
  },
  notFoundComponent: IngestionNotFound,
  component: IngestionPage,
})

function IngestionPage() {
  const { project, ingestion: id } = Route.useParams()
  const projectCrumb = useProjectCrumb(project)
  const { created } = Route.useSearch()
  const { data: ingestion } = useSuspenseQuery(ingestionQuery(project, id))
  const runs = useQuery(runsQuery(project, id))
  const start = useStartRun(project, id)
  const remove = useDeleteIngestion(project, id)
  const navigate = useNavigate()
  const canManage = useCanManageProject(project)
  // Python code runs only once an owner publishes a version of it, and its packages are
  // installed. It names its tables itself: a full refresh starts them all over.
  const python = ingestion.source.kind === 'python'
  const owner = { project, family: 'ingestions' as const, id }
  const target = usePublishedTarget({
    owner,
    published: python,
    current: ingestion.published_version,
    runs: runs.data,
    isStarting: start.isPending,
  })
  const [refreshing, setRefreshing] = useState<string[] | null>(null)
  const allNames = ingestion.tables
  const params = { project, ingestion: id }

  function startFullRefresh(tables: string[]) {
    start.mutate(
      {
        full_refresh: true,
        // All of them: the run follows the ingestion's tables as they are when it starts.
        tables: tables.length === allNames.length ? null : tables,
      },
      {
        onSuccess: (run) => {
          setRefreshing(null)
          target.setStartedRun(run)
        },
      },
    )
  }

  return (
    <DetailPage
      kind="Ingestion"
      breadcrumb={[
        projectCrumb,
        { label: 'Ingestions', to: '/p/$project/ingestions', params: { project } },
        { label: ingestion.display_name },
      ]}
      title={ingestion.display_name}
      badge={target.latestRun && <StatusBadge status={target.latestRun.status} />}
      summary={
        <>
          From{' '}
          {python ? (
            <IngestionFrom project={project} ingestion={ingestion} />
          ) : (
            <ConnectorFrom project={project} ingestion={ingestion} />
          )}{' '}
          into{' '}
          <IngestionTarget project={project} ingestion={ingestion} />
        </>
      }
      action={
        <TargetRunActions
          published={python}
          canManage={canManage}
          waiting={target.waiting}
          disabled={target.runDisabled}
          title={target.code.why}
          onPublish={() => target.setPublishing(true)}
          onRun={() => start.mutate(undefined, { onSuccess: (run) => target.setStartedRun(run) })}
        />
      }
      menu={
        <MenuItem disabled={target.runDisabled} onClick={() => setRefreshing(allNames)}>
          <Icon name="refresh" />
          Run full refresh
        </MenuItem>
      }
      remove={
        canManage
          ? {
              noun: 'ingestion',
              name: ingestion.display_name,
              remove,
              onDeleted: () => void navigate({ to: '/p/$project/ingestions', params: { project } }),
              children: (
                <p>
                  This deletes the ingestion and the history of its runs.{' '}
                  {ingestion.volume
                    ? 'The files it copied stay in the volume.'
                    : 'The tables it wrote stay in the catalog.'}
                </p>
              ),
            }
          : undefined
      }
      tabs={[
        { label: 'Overview', to: '/p/$project/ingestions/$ingestion', params },
        {
          label: 'Runs',
          to: '/p/$project/ingestions/$ingestion/runs',
          params,
          count: runs.data?.length,
        },
        ...(python
          ? [
              {
                label: 'Versions',
                to: '/p/$project/ingestions/$ingestion/versions' as const,
                params,
              },
            ]
          : []),
        ...(canManage
          ? [
              {
                label: 'Settings',
                to: '/p/$project/ingestions/$ingestion/settings' as const,
                params,
              },
            ]
          : []),
      ]}
    >
      <TargetRunBanners
        project={project}
        owner={owner}
        noun="ingestion"
        label={ingestion.display_name}
        created={created}
        onDismissCreated={() => void navigate({ to: '.', search: {}, replace: true })}
        startedRun={target.startedRun}
        onDismissStartedRun={() => target.setStartedRun(null)}
        code={target.code}
        canManage={canManage}
        versions={
          <Link to="/p/$project/ingestions/$ingestion/versions" params={params}>
            Versions
          </Link>
        }
        error={start.error}
        needsOrchestrator={target.needsOrchestrator}
        publishing={target.publishing}
        onPublishingChange={target.setPublishing}
      />
      <Outlet />
      <FullRefreshNotice
        open={refreshing !== null}
        disabled={start.isPending || target.waiting || (!python && (refreshing?.length ?? 0) === 0)}
        onStart={() => refreshing && startFullRefresh(refreshing)}
        onCancel={() => setRefreshing(null)}
      >
        {python ? (
          <p>
            A full refresh empties the tables its code loads, forgets how far earlier runs got,
            and loads every row again. The tables keep their history.
          </p>
        ) : ingestion.volume ? (
          <p>
            A full refresh copies every file of the sets you pick again, up to date or not. Use it
            when copies were changed in the volume. Copies of files gone from the bucket stay.
          </p>
        ) : (
          <p>
            A full refresh empties the tables you pick, forgets how far earlier runs got, and copies
            every row again. Use it when a table has drifted from the source, such as after rows
            were deleted there. The tables keep their history.
          </p>
        )}
        {refreshing !== null && !python && (
          <fieldset>
            {allNames.map((name) => (
              <Checkbox
                key={name}
                checked={refreshing.includes(name)}
                onCheckedChange={(checked) =>
                  setRefreshing(
                    checked
                      ? allNames.filter((n) => n === name || refreshing.includes(n))
                      : refreshing.filter((n) => n !== name),
                  )
                }
              >
                <code>{name}</code>
              </Checkbox>
            ))}
          </fieldset>
        )}
      </FullRefreshNotice>
    </DetailPage>
  )
}

/** Its connection, and the title of the connector that reads it. */
function ConnectorFrom({ project, ingestion }: { project: string; ingestion: Ingestion }) {
  const connector = useSourceConnector(ingestion.source.kind)
  return <IngestionFrom project={project} ingestion={ingestion} title={connector.title} />
}

function IngestionNotFound() {
  const { ingestion: id } = Route.useParams()
  return (
    <>
      <h1 className="sr-only">Ingestion</h1>
      <EmptyState title="Ingestion not found" className="m-8">
        There is no ingestion with the id <code>{id}</code> in this project.
      </EmptyState>
    </>
  )
}
