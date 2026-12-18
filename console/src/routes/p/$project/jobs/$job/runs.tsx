import { useQuery } from '@tanstack/react-query'
import { createFileRoute } from '@tanstack/react-router'
import { jobRunsQuery, useCancelJobRun } from '@/features/jobs/api'
import { TargetRunsTable } from '@/features/runs/TargetRunsTable'

export const Route = createFileRoute('/p/$project/jobs/$job/runs')({
  component: JobRuns,
})

function JobRuns() {
  const { project, job: slug } = Route.useParams()
  const runs = useQuery(jobRunsQuery(project, slug))
  const cancel = useCancelJobRun(project, slug)

  return (
    <TargetRunsTable
      project={project}
      kind="job"
      runs={runs.data}
      isPending={runs.isPending}
      error={runs.error}
      onCancel={(runId) => cancel.mutate(runId)}
      cancelling={cancel.isPending}
      cancelError={cancel.error}
    />
  )
}
