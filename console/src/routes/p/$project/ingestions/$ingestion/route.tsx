import { useQuery, useSuspenseQuery } from '@tanstack/react-query'
import { createFileRoute, Link, notFound, Outlet, useMatchRoute, useNavigate } from '@tanstack/react-router'
import { useState } from 'react'
import { ApiError } from '@/api/client'
import { Icon } from '@/components/Icon'
import { DetailPage } from '@/components/templates/DetailPage'
import { Checkbox } from '@/components/ui/Checkbox'
import { Fieldset } from '@/components/ui/Field'
import { MenuItem } from '@/components/ui/Menu'
import { connectorsQuery, volumeSourceQuery } from '@/features/connections/api'
import {
  ingestionQuery,
  runsQuery,
  useDeleteIngestion,
  useStartRun,
} from '@/features/ingestions/api'
import { FullRefreshNotice } from '@/features/ingestions/FullRefreshNotice'
import { IngestionNotFound } from '@/features/ingestions/IngestionNotFound'
import { useCanManageProject } from '@/features/projects/api'
import { useProjectCrumb } from '@/features/projects/useProjectCrumb'
import { TargetAside } from '@/features/runs/TargetAside'
import { canPublish, publisherOf } from '@/features/versions/permissions'
import { TargetRunActions, TargetRunBanners } from '@/features/versions/TargetRunControls'
import { usePublishedTarget } from '@/features/versions/usePublishedTarget'
import { doneSearch } from '@/lib/done'

export const Route = createFileRoute('/p/$project/ingestions/$ingestion')({
  staticData: { template: true },
  validateSearch: doneSearch,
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
  notFoundComponent: NotFound,
  component: IngestionPage,
})

function IngestionPage() {
  const { project, ingestion: id } = Route.useParams()
  const projectCrumb = useProjectCrumb(project)
  const { created, saved } = Route.useSearch()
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
  const publishable = python && canPublish('ingestions', ingestion, canManage)
  const [refreshing, setRefreshing] = useState<string[] | null>(null)
  const allNames = ingestion.tables
  const params = { project, ingestion: id }
  const onOverview = Boolean(
    useMatchRoute()({ to: '/p/$project/ingestions/$ingestion', params }),
  )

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
      edit={
        canManage ? { to: '/p/$project/ingestions/$ingestion/edit', params } : undefined
      }
      action={
        <TargetRunActions
          canPublish={publishable}
          waiting={target.waiting}
          disabled={target.runDisabled}
          title={target.code.why}
          onPublish={() => target.setPublishing(true)}
          onRun={() => start.mutate(undefined, { onSuccess: (run) => target.setStartedRun(run) })}
        />
      }
      menu={
        ingestion.use_permission && (
          <MenuItem disabled={target.runDisabled} onClick={() => setRefreshing(allNames)}>
            <Icon name="refresh" />
            Run full refresh
          </MenuItem>
        )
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
      ]}
      banner={
        <TargetRunBanners
          project={project}
          owner={owner}
          noun="ingestion"
          label={ingestion.display_name}
          runAs={ingestion.run_as}
          missingGrants={ingestion.missing_grants}
          created={created}
          saved={saved}
          onDismissDone={() => void navigate({ to: '.', search: {}, replace: true })}
          startedRun={target.startedRun}
          onDismissStartedRun={() => target.setStartedRun(null)}
          code={target.code}
          canPublish={publishable}
          publisher={publisherOf('ingestions', ingestion)}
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
      }
      aside={
        onOverview && (
          <TargetAside
            project={project}
            kind="ingestion"
            target={ingestion}
            published={python}
            latestRun={target.latestRun}
          />
        )
      }
    >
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
          <Fieldset legend="Tables" className="gap-2">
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
          </Fieldset>
        )}
      </FullRefreshNotice>
    </DetailPage>
  )
}

function NotFound() {
  return <IngestionNotFound id={Route.useParams().ingestion} />
}
