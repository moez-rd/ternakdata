import { useSuspenseQuery } from '@tanstack/react-query'
import { createFileRoute } from '@tanstack/react-router'
import { Details } from '@/components/ui/Details'
import {
  transformationQuery,
  useCodeSource,
  useTransformationKind,
} from '@/features/transformations/api'
import { TransformationDetails } from '@/features/transformations/TransformationFields'
import { formatDateTime } from '@/lib/format'

export const Route = createFileRoute('/p/$project/transformations/$transformation/')({
  component: TransformationOverview,
})

function TransformationOverview() {
  const { project, transformation: slug } = Route.useParams()
  const { data: transformation } = useSuspenseQuery(transformationQuery(project, slug))
  const kind = useTransformationKind(transformation.kind)
  const source = useCodeSource(transformation.code.kind)

  return (
    <Details>
      <dt>Slug</dt>
      <dd>
        <code>{transformation.slug}</code>
      </dd>
      <dt>Kind</dt>
      <dd>{kind.title}</dd>
      <dt>Code</dt>
      <dd>
        {source.title}
        {transformation.has_code_secret && (
          <span className="text-muted"> (with a {source.secret.label.toLowerCase()})</span>
        )}
      </dd>
      <TransformationDetails
        source={source}
        kind={kind}
        code={transformation.code}
        settings={transformation.settings}
      />
      <dt>Into</dt>
      <dd>
        <code>
          {transformation.catalog}.{transformation.namespace}
        </code>
        , and the schemas its models name, in catalog <code>{transformation.catalog}</code>
      </dd>
      <dt>Created</dt>
      <dd>{formatDateTime(transformation.created_at)}</dd>
      <dt>Updated</dt>
      <dd>{formatDateTime(transformation.updated_at)}</dd>
    </Details>
  )
}
