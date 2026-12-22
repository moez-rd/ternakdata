import { useQuery, useSuspenseQuery } from '@tanstack/react-query'
import { createFileRoute, Link, notFound, Outlet, useNavigate } from '@tanstack/react-router'
import { useState } from 'react'
import { ApiError } from '@/api/client'
import { Icon } from '@/components/Icon'
import { StatusBadge } from '@/components/StatusBadge'
import { DetailPage } from '@/components/templates/DetailPage'
import { EmptyState } from '@/components/ui/EmptyState'
import { MenuItem } from '@/components/ui/Menu'
import { FullRefreshNotice } from '@/features/ingestions/FullRefreshNotice'
import { useCanManageProject } from '@/features/projects/api'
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
import { useProjectCrumb } from '@/features/projects/useProjectCrumb'
import { needsValues, parametersOf } from '@/features/transformations/parameters'
import { RunParametersDialog } from '@/features/transformations/RunParametersDialog'
import { TargetRunActions, TargetRunBanners } from '@/features/versions/TargetRunControls'
import { usePublishedTarget } from '@/features/versions/usePublishedTarget'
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
  const { project, transformation: id } = Route.useParams()
  const projectCrumb = useProjectCrumb(project)
  const { created } = Route.useSearch()
  const { data: transformation } = useSuspenseQuery(transformationQuery(project, id))
  const runs = useQuery(transformationRunsQuery(project, id))
  const start = useStartTransformationRun(project, id)
  const remove = useDeleteTransformation(project, id)
  const navigate = useNavigate()
  const canManage = useCanManageProject(project)
  const kind = useTransformationKind(transformation.kind)
  const source = useCodeSource(transformation.code.kind)
  // Code from a workspace runs only once an owner publishes a version of it, and its
  // packages are installed.
  const owner = { project, family: 'transformations' as const, id }
  const target = usePublishedTarget({
    owner,
    published: source.published,
    current: transformation.published_version,
    runs: runs.data,
    isStarting: start.isPending,
  })
  const [confirmingRefresh, setConfirmingRefresh] = useState(false)
  // A Python transformation's parameters, asked for before a run that sets them.
  const parameters = parametersOf(transformation)
  const [askingValues, setAskingValues] = useState(false)
  const params = { project, transformation: id }

  return (
    <DetailPage
      kind="Transformation"
      breadcrumb={[
        projectCrumb,
        { label: 'Transformations', to: '/p/$project/transformations', params: { project } },
        { label: transformation.display_name },
      ]}
      title={transformation.display_name}
      badge={target.latestRun && <StatusBadge status={target.latestRun.status} />}
      summary={
        <>
          {kind.title} from <code>{transformation.code_location}</code> into{' '}
          <code>
            {transformation.catalog}.{transformation.namespace}
          </code>
        </>
      }
      action={
        <TargetRunActions
          published={source.published}
          canManage={canManage}
          waiting={target.waiting}
          disabled={target.runDisabled}
          title={target.code.why}
          onPublish={() => target.setPublishing(true)}
          onRun={() =>
            needsValues(parameters)
              ? setAskingValues(true)
              : start.mutate(undefined, { onSuccess: (run) => target.setStartedRun(run) })
          }
        />
      }
      menu={
        transformation.kind === 'dbt' ? (
          <MenuItem disabled={target.runDisabled} onClick={() => setConfirmingRefresh(true)}>
            <Icon name="refresh" />
            Run full refresh
          </MenuItem>
        ) : parameters.length > 0 ? (
          <MenuItem disabled={target.runDisabled} onClick={() => setAskingValues(true)}>
            <Icon name="play" />
            Run with parameters…
          </MenuItem>
        ) : undefined
      }
      remove={
        canManage
          ? {
              noun: 'transformation',
              name: transformation.display_name,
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
      <TargetRunBanners
        project={project}
        owner={owner}
        noun="transformation"
        label={transformation.display_name}
        created={created}
        onDismissCreated={() => void navigate({ to: '.', search: {}, replace: true })}
        startedRun={target.startedRun}
        onDismissStartedRun={() => target.setStartedRun(null)}
        code={target.code}
        canManage={canManage}
        versions={
          <Link to="/p/$project/transformations/$transformation/versions" params={params}>
            Versions
          </Link>
        }
        error={askingValues ? null : start.error}
        needsOrchestrator={target.needsOrchestrator}
        publishing={target.publishing}
        onPublishingChange={target.setPublishing}
      />
      <Outlet />
      <RunParametersDialog
        label={transformation.display_name}
        parameters={parameters}
        open={askingValues}
        onOpenChange={(open) => {
          setAskingValues(open)
          start.reset()
        }}
        pending={start.isPending}
        error={askingValues ? start.error : null}
        onRun={(values) =>
          start.mutate(
            { parameters: values },
            {
              onSuccess: (run) => {
                setAskingValues(false)
                target.setStartedRun(run)
              },
            },
          )
        }
      />
      <FullRefreshNotice
        open={confirmingRefresh}
        disabled={start.isPending || target.waiting}
        onStart={() =>
          start.mutate(
            { command: 'build', select: [], exclude: [], full_refresh: true },
            {
              onSuccess: (run) => {
                setConfirmingRefresh(false)
                target.setStartedRun(run)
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
  const { transformation: id } = Route.useParams()
  return (
    <>
      <h1 className="sr-only">Transformation</h1>
      <EmptyState title="Transformation not found" className="m-8">
        There is no transformation with the id <code>{id}</code> in this project.
      </EmptyState>
    </>
  )
}
