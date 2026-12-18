import { useSuspenseQuery } from '@tanstack/react-query'
import { createFileRoute, Link } from '@tanstack/react-router'
import { Icon } from '@/components/Icon'
import { EmptyState } from '@/components/ui/EmptyState'
import {
  Table,
  TableBody,
  TableCell,
  TableColumnHeader,
  TableHead,
  TableRow,
  TableRowHeader,
} from '@/components/ui/Table'
import { useCanManageProject } from '@/features/projects/api'
import { endpointsQuery } from '@/features/sharing/api'
import { buttonStyles } from '@/lib/styles'

export const Route = createFileRoute('/p/$project/sharing/$share/_tabs/')({
  component: ShareEndpoints,
})

function ShareEndpoints() {
  const { project, share: slug } = Route.useParams()
  const { data: endpoints } = useSuspenseQuery(endpointsQuery(project, slug))
  const canManage = useCanManageProject(project)

  if (endpoints.length === 0) {
    return (
      <EmptyState
        title="No endpoints yet"
        action={
          canManage && (
            <Link
              to="/p/$project/sharing/$share/endpoints/new"
              params={{ project, share: slug }}
              className={buttonStyles('quiet')}
            >
              <Icon name="plus" />
              Create endpoint
            </Link>
          )
        }
      >
        {canManage
          ? 'A query endpoint runs a fixed SELECT query with typed parameters.'
          : 'The project owners create them.'}
      </EmptyState>
    )
  }

  return (
    <Table className="min-w-[36rem]">
      <TableHead>
        <TableRow>
          <TableColumnHeader>Name</TableColumnHeader>
          <TableColumnHeader>Parameters</TableColumnHeader>
          <TableColumnHeader>Most rows</TableColumnHeader>
        </TableRow>
      </TableHead>
      <TableBody>
        {endpoints.map((endpoint) => (
          <TableRow key={endpoint.id}>
            <TableRowHeader>
              <div>
                <Link
                  to="/p/$project/sharing/$share/endpoints/$endpoint"
                  params={{ project, share: slug, endpoint: endpoint.slug }}
                >
                  {endpoint.display_name}
                </Link>
                {endpoint.description && (
                  <div className="font-normal text-muted">{endpoint.description}</div>
                )}
              </div>
            </TableRowHeader>
            <TableCell>
              {endpoint.parameters.length === 0 ? (
                <span className="text-muted">-</span>
              ) : (
                endpoint.parameters.map((parameter, index) => (
                  <span key={parameter.name}>
                    {index > 0 && ', '}
                    <code>{parameter.name}</code>
                  </span>
                ))
              )}
            </TableCell>
            <TableCell className="tabular-nums">{endpoint.max_rows.toLocaleString()}</TableCell>
          </TableRow>
        ))}
      </TableBody>
    </Table>
  )
}
