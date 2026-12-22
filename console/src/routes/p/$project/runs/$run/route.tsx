import { useQuery, useSuspenseQuery } from '@tanstack/react-query'
import { createFileRoute, notFound, Outlet } from '@tanstack/react-router'
import type { ReactNode } from 'react'
import { ApiError } from '@/api/client'
import { Icon } from '@/components/Icon'
import { StatusBadge } from '@/components/StatusBadge'
import { DetailPage } from '@/components/templates/DetailPage'
import { Button } from '@/components/ui/Button'
import { EmptyState } from '@/components/ui/EmptyState'
import type { TabLink } from '@/components/ui/Tabs'
import { useProjectCrumb } from '@/features/projects/useProjectCrumb'
import { isActive, runQuery, useCancelRun } from '@/features/runs/api'
import { RunStartedBy, RunTarget } from '@/features/runs/RunLinks'
import { filesSummary, runDuration, runMode, runName } from '@/features/runs/runs'
import { RunAsLink } from '@/features/service-accounts/RunAs'
import { transformationQuery } from '@/features/transformations/api'
import { formatDateTime } from '@/lib/format'

// A run: how it goes or went, with its log, and for a notebook's run what it kept (Output).
export const Route = createFileRoute('/p/$project/runs/$run')({
  staticData: { template: true },
  loader: async ({ context, params }) => {
    try {
      await context.queryClient.ensureQueryData(runQuery(params.project, params.run))
    } catch (error) {
      if (error instanceof ApiError && (error.status === 404 || error.status === 422)) {
        throw notFound()
      }
      throw error
    }
  },
  notFoundComponent: RunNotFound,
  component: RunPage,
})

function RunPage() {
  const { project, run: runId } = Route.useParams()
  const projectCrumb = useProjectCrumb(project)
  const { data: run } = useSuspenseQuery(runQuery(project, runId))
  const cancel = useCancelRun(project, runId)
  const stopping = run.cancel_requested_at !== null || cancel.isPending
  const transformation = useQuery({
    ...transformationQuery(project, run.target.id),
    enabled: run.target.kind === 'transformation',
  })
  const tabs: TabLink[] = [{ label: 'Log', to: '/p/$project/runs/$run', params: { project, run: runId } }]
  if (transformation.data?.kind === 'notebook') {
    tabs.push({ label: 'Output', to: '/p/$project/runs/$run/output', params: { project, run: runId } })
  }

  return (
    <DetailPage
      kind="Run"
      breadcrumb={[
        projectCrumb,
        { label: 'Runs', to: '/p/$project/runs', params: { project } },
        { label: runName(run) },
      ]}
      title={`Run ${runName(run)}`}
      badge={<StatusBadge status={run.status} />}
      summary={
        <span className="flex flex-wrap gap-x-6 gap-y-1">
          <Fact label="Target">
            <RunTarget project={project} run={run} />
          </Fact>
          <Fact label="Started by">
            <RunStartedBy project={project} run={run} />
          </Fact>
          <Fact label="Runs as">
            {run.run_as ? <RunAsLink project={project} account={run.run_as} /> : '-'}
          </Fact>
          <Fact label="Started">{run.started_at ? formatDateTime(run.started_at) : '-'}</Fact>
          <Fact label="Duration">{runDuration(run) || '-'}</Fact>
          <Fact label="Mode">
            {run.details_visible ? runMode(run) : <span className="text-muted">Hidden</span>}
          </Fact>
          {run.code_version !== null && <Fact label="Code">Version {run.code_version}</Fact>}
          {filesSummary(run) && <Fact label="Files">{filesSummary(run)}</Fact>}
        </span>
      }
      action={
        isActive(run) && (
          <Button type="button" variant="quiet" disabled={stopping} onClick={() => cancel.mutate()}>
            <Icon name="close" />
            {stopping ? 'Stopping…' : 'Cancel run'}
          </Button>
        )
      }
      tabs={tabs}
    >
      <Outlet />
    </DetailPage>
  )
}

/** One fact in the header: its label, muted, then its value. */
function Fact({ label, children }: { label: string; children: ReactNode }) {
  return (
    <span className="whitespace-nowrap">
      <span className="text-muted">{label} </span>
      {children}
    </span>
  )
}

function RunNotFound() {
  return (
    <>
      <h1 className="sr-only">Run</h1>
      <EmptyState title="Run not found" className="m-8">
        It may belong to a target since deleted: a target's runs go with it.
      </EmptyState>
    </>
  )
}
