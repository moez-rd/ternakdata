import { useQuery } from '@tanstack/react-query'
import { createFileRoute } from '@tanstack/react-router'
import { runsQuery, useCancelRun } from '@/features/ingestions/api'
import { TargetRunsTable } from '@/features/runs/TargetRunsTable'

export const Route = createFileRoute('/p/$project/ingestions/$ingestion/runs')({
  component: IngestionRuns,
})

function IngestionRuns() {
  const { project, ingestion: slug } = Route.useParams()
  const runs = useQuery(runsQuery(project, slug))
  const cancel = useCancelRun(project, slug)

  return (
    <TargetRunsTable
      project={project}
      kind="ingestion"
      runs={runs.data}
      isPending={runs.isPending}
      error={runs.error}
      onCancel={(runId) => cancel.mutate(runId)}
      cancelling={cancel.isPending}
      cancelError={cancel.error}
    />
  )
}
