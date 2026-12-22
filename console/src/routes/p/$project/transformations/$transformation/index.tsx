import { useSuspenseQuery } from '@tanstack/react-query'
import { createFileRoute } from '@tanstack/react-router'
import {
  Table,
  TableBody,
  TableCell,
  TableColumnHeader,
  TableHead,
  TableRow,
  TableRowHeader,
} from '@/components/ui/Table'
import { transformationQuery } from '@/features/transformations/api'
import { parametersOf } from '@/features/transformations/parameters'
import { TransformationFlow } from '@/features/transformations/TransformationFlow'

export const Route = createFileRoute('/p/$project/transformations/$transformation/')({
  component: TransformationOverview,
})

function TransformationOverview() {
  const { project, transformation: id } = Route.useParams()
  const { data: transformation } = useSuspenseQuery(transformationQuery(project, id))
  const parameters = parametersOf(transformation)

  return (
    <>
      <TransformationFlow project={project} transformation={transformation} />
      {parameters.length > 0 && (
        <section className="flex flex-col gap-3">
          <h2 className="m-0">Parameters</h2>
          <Table>
            <TableHead>
              <TableRow>
                <TableColumnHeader>Name</TableColumnHeader>
                <TableColumnHeader>Type</TableColumnHeader>
                <TableColumnHeader>Default</TableColumnHeader>
                <TableColumnHeader>Description</TableColumnHeader>
              </TableRow>
            </TableHead>
            <TableBody>
              {parameters.map((parameter) => (
                <TableRow key={parameter.name}>
                  <TableRowHeader>{parameter.name}</TableRowHeader>
                  <TableCell>{parameter.type}</TableCell>
                  <TableCell>
                    {parameter.default ?? <span className="text-muted">Set by every run</span>}
                  </TableCell>
                  <TableCell>{parameter.description}</TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </section>
      )}
    </>
  )
}
