import { useQuery, useSuspenseQuery } from '@tanstack/react-query'
import { createFileRoute, Link, notFound, Outlet, useNavigate } from '@tanstack/react-router'
import { useState } from 'react'
import { ApiError, type Run } from '@/api/client'
import { ErrorMessage } from '@/components/ErrorMessage'
import { Icon } from '@/components/Icon'
import { StatusBadge } from '@/components/StatusBadge'
import { DetailPage } from '@/components/templates/DetailPage'
import { Banner } from '@/components/ui/Banner'
import { Button } from '@/components/ui/Button'
import { EmptyState } from '@/components/ui/EmptyState'
import { MenuItem } from '@/components/ui/Menu'
import { FullRefreshNotice } from '@/features/ingestions/FullRefreshNotice'
import { useCanManageProject } from '@/features/projects/api'
import { isQueued } from '@/features/runs/api'
import { NoOrchestrator } from '@/features/runs/NoOrchestrator'
import { runName } from '@/features/runs/runs'
import {
  codeSourcesQuery,
  transformationKindsQuery,
  transformationQuery,
  transformationRunsQuery,
  useCodeSource,
  useDeleteTransformation,
  useStartTransformationRun,
  useTransformationKind,
} from '@/features/transformations/api'
import { PublishDialog } from '@/features/transformations/PublishDialog'
import { createdSearch } from '@/lib/created'

export const Route = createFileRoute('/p/$project/transformations/$transformation')({
  staticData: { template: true },
  validateSearch: createdSearch,
  loader: async ({ context, params }) => {
    try {
      await Promise.all([
        context.queryClient.ensureQueryData(
          transformationQuery(params.project, params.transformation),
        ),
        context.queryClient.ensureQueryData(transformationKindsQuery),
        context.queryClient.ensureQueryData(codeSourcesQuery),
      ])
    } catch (error) {
      if (error instanceof ApiError && error.status === 404) {
        throw notFound()
      }
      throw error
    }
  },
  notFoundComponent: TransformationNotFound,
  component: TransformationPage,
})

function TransformationPage() {
  const { project, transformation: slug } = Route.useParams()
  const { created } = Route.useSearch()
  const { data: transformation } = useSuspenseQuery(transformationQuery(project, slug))
  const runs = useQuery(transformationRunsQuery(project, slug))
  const start = useStartTransformationRun(project, slug)
  const remove = useDeleteTransformation(project, slug)
  const navigate = useNavigate()
  const canManage = useCanManageProject(project)
  const kind = useTransformationKind(transformation.kind)
  const source = useCodeSource(transformation.code.kind)
  // Code from a workspace runs only once an owner publishes a version of it.
  const unpublished = source.published && transformation.published_version === null
  const [publishing, setPublishing] = useState(false)
  const [confirmingRefresh, setConfirmingRefresh] = useState(false)
  const [startedRun, setStartedRun] = useState<Run | null>(null)
  const waiting = runs.data?.some(isQueued) ?? false
  const latestRun = runs.data?.[0]
  const params = { project, transformation: slug }

  return (
    <DetailPage
      kind="Transformation"
      breadcrumb={[
        { label: project, to: '/p/$project', params: { project } },
        { label: 'Transformations', to: '/p/$project/transformations', params: { project } },
        { label: transformation.display_name },
      ]}
      title={transformation.display_name}
      badge={latestRun && <StatusBadge status={latestRun.status} />}
      summary={
        <>
          {kind.title} from <code>{transformation.code_location}</code> into{' '}
          <code>
            {transformation.catalog}.{transformation.namespace}
          </code>
        </>
      }
      action={
        <>
          {source.published && canManage && (
            <Button type="button" variant="quiet" onClick={() => setPublishing(true)}>
              <Icon name="upload" />
              Publish
            </Button>
          )}
          <Button
            type="button"
            disabled={start.isPending || waiting || unpublished}
            title={unpublished ? 'Publish a version first: runs run the published code' : undefined}
            onClick={() => start.mutate(undefined, { onSuccess: (run) => setStartedRun(run) })}
          >
            <Icon name="play" />
            {waiting ? 'Queued…' : 'Run'}
          </Button>
        </>
      }
      menu={
        <MenuItem
          disabled={start.isPending || waiting || unpublished}
          onClick={() => setConfirmingRefresh(true)}
        >
          <Icon name="refresh" />
          Run full refresh
        </MenuItem>
      }
      remove={
        canManage
          ? {
              noun: 'transformation',
              slug,
              remove,
              onDeleted: () =>
                void navigate({ to: '/p/$project/transformations', params: { project } }),
              children: (
                <p>
                  This deletes the transformation and the history of its runs. The tables and views
                  it built stay in the catalog.
                </p>
              ),
            }
          : undefined
      }
      tabs={[
        { label: 'Overview', to: '/p/$project/transformations/$transformation', params },
        {
          label: 'Runs',
          to: '/p/$project/transformations/$transformation/runs',
          params,
          count: runs.data?.length,
        },
        ...(source.published
          ? [
              {
                label: 'Versions',
                to: '/p/$project/transformations/$transformation/versions' as const,
                params,
              },
            ]
          : []),
        ...(canManage
          ? [
              {
                label: 'Settings',
                to: '/p/$project/transformations/$transformation/settings' as const,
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
          Created transformation <strong>{transformation.display_name}</strong>. Run it now, or add
          it to a job.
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
      {unpublished && (
        <Banner tone="info" className="mb-0">
          Runs run the version an owner published last, and none is published yet.{' '}
          {canManage
            ? 'Publish the folder to run it.'
            : 'Ask a project owner to publish the folder.'}
        </Banner>
      )}
      <ErrorMessage error={start.error} />
      <NoOrchestrator when={waiting} />
      <Outlet />
      <PublishDialog
        project={project}
        slug={slug}
        label={transformation.display_name}
        open={publishing}
        onOpenChange={setPublishing}
      />
      <FullRefreshNotice
        open={confirmingRefresh}
        disabled={start.isPending || waiting}
        onStart={() =>
          start.mutate(
            { command: 'build', select: [], exclude: [], full_refresh: true },
            {
              onSuccess: (run) => {
                setConfirmingRefresh(false)
                setStartedRun(run)
              },
            },
          )
        }
        onCancel={() => setConfirmingRefresh(false)}
      >
        <p>
          A full refresh runs <code>dbt build --full-refresh</code>: incremental models are built
          again from scratch, from all the data they read, instead of adding to what they hold. It
          takes longer than a usual run.
        </p>
      </FullRefreshNotice>
    </DetailPage>
  )
}

function TransformationNotFound() {
  const { transformation: slug } = Route.useParams()
  return (
    <>
      <h1 className="sr-only">Transformation</h1>
      <EmptyState title="Transformation not found" className="m-8">
        There is no transformation with the slug <code>{slug}</code> in this project.
      </EmptyState>
    </>
  )
}
