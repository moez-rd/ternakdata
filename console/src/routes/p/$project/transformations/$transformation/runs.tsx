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
  const { project, transformation: slug } = Route.useParams()
  const runs = useQuery(transformationRunsQuery(project, slug))
  const cancel = useCancelTransformationRun(project, slug)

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
