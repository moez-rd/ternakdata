import { useQuery, useSuspenseQuery } from '@tanstack/react-query'
import { createFileRoute, Link, notFound, Outlet, useNavigate } from '@tanstack/react-router'
import { useState } from 'react'
import { ApiError, type Ingestion, type Run } from '@/api/client'
import { ErrorMessage } from '@/components/ErrorMessage'
import { Icon } from '@/components/Icon'
import { StatusBadge } from '@/components/StatusBadge'
import { DetailPage } from '@/components/templates/DetailPage'
import { Banner } from '@/components/ui/Banner'
import { Button } from '@/components/ui/Button'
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
import { isQueued } from '@/features/runs/api'
import { NoOrchestrator } from '@/features/runs/NoOrchestrator'
import { runName } from '@/features/runs/runs'
import { installing } from '@/features/versions/api'
import { PublishDialog } from '@/features/versions/PublishDialog'
import { PublishedCodeNotices } from '@/features/versions/PublishedCodeNotices'
import { usePublishedCode } from '@/features/versions/usePublishedCode'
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
  const { project, ingestion: slug } = Route.useParams()
  const { created } = Route.useSearch()
  const { data: ingestion } = useSuspenseQuery(ingestionQuery(project, slug))
  const runs = useQuery(runsQuery(project, slug))
  const start = useStartRun(project, slug)
  const remove = useDeleteIngestion(project, slug)
  const navigate = useNavigate()
  const canManage = useCanManageProject(project)
  // Python code runs only once an owner publishes a version of it, and its packages are
  // installed. It names its tables itself: a full refresh starts them all over.
  const python = ingestion.source.kind === 'python'
  const code = usePublishedCode(
    { project, family: 'ingestions', slug },
    python,
    ingestion.published_version,
  )
  const [publishing, setPublishing] = useState(false)
  const [refreshing, setRefreshing] = useState<string[] | null>(null)
  const [startedRun, setStartedRun] = useState<Run | null>(null)
  const waiting = runs.data?.some(isQueued) ?? false
  const latestRun = runs.data?.[0]
  const allNames = ingestion.tables
  const params = { project, ingestion: slug }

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
          setStartedRun(run)
        },
      },
    )
  }

  return (
    <DetailPage
      kind="Ingestion"
      breadcrumb={[
        { label: project, to: '/p/$project', params: { project } },
        { label: 'Ingestions', to: '/p/$project/ingestions', params: { project } },
        { label: ingestion.display_name },
      ]}
      title={ingestion.display_name}
      badge={latestRun && <StatusBadge status={latestRun.status} />}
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
        <>
          {python && canManage && (
            <Button type="button" variant="quiet" onClick={() => setPublishing(true)}>
              <Icon name="upload" />
              Publish
            </Button>
          )}
          <Button
            type="button"
            disabled={start.isPending || waiting || code.unrunnable}
            title={code.why}
            onClick={() => start.mutate(undefined, { onSuccess: (run) => setStartedRun(run) })}
          >
            <Icon name="play" />
            {waiting ? 'Queued…' : 'Run'}
          </Button>
        </>
      }
      menu={
        <MenuItem
          disabled={start.isPending || waiting || code.unrunnable}
          onClick={() => setRefreshing(allNames)}
        >
          <Icon name="refresh" />
          Run full refresh
        </MenuItem>
      }
      remove={
        canManage
          ? {
              noun: 'ingestion',
              slug,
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
      {created && (
        <Banner
          tone="ok"
          role="status"
          className="mb-0"
          onDismiss={() => void navigate({ to: '.', search: {}, replace: true })}
        >
          Created ingestion <strong>{ingestion.display_name}</strong>. Run it now, or add it to a
          job.
        </Banner>
      )}
      {startedRun && (
        <Banner
          tone="ok"
          role="status"
          className="mb-0"
          onDismiss={() => setStartedRun(null)}
        >
          Started run{' '}
          <Link to="/p/$project/runs/$run" params={{ project, run: startedRun.id }}>
            {runName(startedRun)}
          </Link>
          .
        </Banner>
      )}
      <PublishedCodeNotices
        code={code}
        current={ingestion.published_version}
        canManage={canManage}
        versions={
          <Link to="/p/$project/ingestions/$ingestion/versions" params={params}>
            Versions
          </Link>
        }
      />
      <ErrorMessage error={start.error} />
      <NoOrchestrator when={waiting || installing(code.packages)} />
      <Outlet />
      <PublishDialog
        owner={{ project, family: 'ingestions', slug }}
        label={ingestion.display_name}
        open={publishing}
        onOpenChange={setPublishing}
      />
      <FullRefreshNotice
        open={refreshing !== null}
        disabled={start.isPending || waiting || (!python && (refreshing?.length ?? 0) === 0)}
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
  const { ingestion: slug } = Route.useParams()
  return (
    <>
      <h1 className="sr-only">Ingestion</h1>
      <EmptyState title="Ingestion not found" className="m-8">
        There is no ingestion with the slug <code>{slug}</code> in this project.
      </EmptyState>
    </>
  )
}
