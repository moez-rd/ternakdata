import { useSuspenseQuery } from '@tanstack/react-query'
import { createFileRoute } from '@tanstack/react-router'
import { transformationQuery } from '@/features/transformations/api'
import { TransformationFlow } from '@/features/transformations/TransformationFlow'

export const Route = createFileRoute('/p/$project/transformations/$transformation/')({
  component: TransformationOverview,
})

function TransformationOverview() {
  const { project, transformation: id } = Route.useParams()
  const { data: transformation } = useSuspenseQuery(transformationQuery(project, id))
  return <TransformationFlow project={project} transformation={transformation} />
}
