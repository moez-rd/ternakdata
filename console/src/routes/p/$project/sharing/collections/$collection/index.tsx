import { useSuspenseQuery } from '@tanstack/react-query'
import { createFileRoute, Link } from '@tanstack/react-router'
import { ErrorMessage } from '@/components/ErrorMessage'
import { Button } from '@/components/ui/Button'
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
import { collectionEndpointsQuery, useRemoveFromCollection } from '@/features/sharing/api'
import { ParameterNames } from '@/features/sharing/ParameterNames'

export const Route = createFileRoute('/p/$project/sharing/collections/$collection/')({
  component: CollectionEndpoints,
})

function CollectionEndpoints() {
  const { project, collection: id } = Route.useParams()
  const { data: endpoints } = useSuspenseQuery(collectionEndpointsQuery(project, id))
  const canManage = useCanManageProject(project)
  const remove = useRemoveFromCollection(project, id)

  if (endpoints.length === 0) {
    return (
      <EmptyState title="No endpoints yet">
        {canManage
          ? 'Add query endpoints of the project, so that its consumers can call them.'
          : 'The project owners add them.'}
      </EmptyState>
    )
  }

  return (
    <>
      <Table className="min-w-[36rem]">
        <TableHead>
          <TableRow>
            <TableColumnHeader>Name</TableColumnHeader>
            <TableColumnHeader>Parameters</TableColumnHeader>
            <TableColumnHeader>Most rows</TableColumnHeader>
            {canManage && <TableColumnHeader aria-label="Actions" />}
          </TableRow>
        </TableHead>
        <TableBody>
          {endpoints.map((endpoint) => (
            <TableRow key={endpoint.id}>
              <TableRowHeader>
                <div>
                  <Link
                    to="/p/$project/sharing/endpoints/$endpoint"
                    params={{ project, endpoint: endpoint.id }}
                  >
                    {endpoint.display_name}
                  </Link>
                  {endpoint.description && (
                    <div className="font-normal text-muted">{endpoint.description}</div>
                  )}
                </div>
              </TableRowHeader>
              <TableCell>
                <ParameterNames parameters={endpoint.parameters} />
              </TableCell>
              <TableCell className="tabular-nums">{endpoint.max_rows.toLocaleString()}</TableCell>
              {canManage && (
                <TableCell>
                  <Button
                    type="button"
                    variant="quiet"
                    size="sm"
                    aria-label={`Remove ${endpoint.display_name}`}
                    disabled={remove.isPending}
                    onClick={() => remove.mutate(endpoint.id)}
                  >
                    Remove
                  </Button>
                </TableCell>
              )}
            </TableRow>
          ))}
        </TableBody>
      </Table>
      <ErrorMessage error={remove.error} />
    </>
  )
}
