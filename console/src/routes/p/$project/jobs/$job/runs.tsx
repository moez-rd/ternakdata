import { useQuery, useSuspenseQuery } from '@tanstack/react-query'
import { createFileRoute } from '@tanstack/react-router'
import { jobQuery, jobRunsQuery, useCancelJobRun } from '@/features/jobs/api'
import { TargetRunsTable } from '@/features/runs/TargetRunsTable'

export const Route = createFileRoute('/p/$project/jobs/$job/runs')({
  component: JobRuns,
})

function JobRuns() {
  const { project, job: id } = Route.useParams()
  const { data: job } = useSuspenseQuery(jobQuery(project, id))
  const runs = useQuery(jobRunsQuery(project, id))
  const cancel = useCancelJobRun(project, id)

  return (
    <TargetRunsTable
      project={project}
      kind={job.script ? 'script' : 'job'}
      runs={runs.data}
      isPending={runs.isPending}
      error={runs.error}
      onCancel={(runId) => cancel.mutate(runId)}
      cancelling={cancel.isPending}
      cancelError={cancel.error}
    />
  )
}
