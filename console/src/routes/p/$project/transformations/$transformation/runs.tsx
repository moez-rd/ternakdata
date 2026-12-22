import { useQuery } from '@tanstack/react-query'
import { createFileRoute } from '@tanstack/react-router'
import { TargetRunsTable } from '@/features/runs/TargetRunsTable'
import {
  transformationRunsQuery,
  useCancelTransformationRun,
} from '@/features/transformations/api'

export const Route = createFileRoute('/p/$project/transformations/$transformation/runs')({
  component: TransformationRuns,
})

function TransformationRuns() {
  const { project, transformation: id } = Route.useParams()
  const runs = useQuery(transformationRunsQuery(project, id))
  const cancel = useCancelTransformationRun(project, id)

  return (
    <TargetRunsTable
      project={project}
      kind="transformation"
      runs={runs.data}
      isPending={runs.isPending}
      error={runs.error}
      onCancel={(runId) => cancel.mutate(runId)}
      cancelling={cancel.isPending}
      cancelError={cancel.error}
    />
  )
}
