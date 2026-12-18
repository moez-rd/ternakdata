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
import { tableQuery } from '@/features/catalogs/api'
import { fromNamespaceParam } from '@/features/catalogs/paths'

export const Route = createFileRoute('/p/$project/catalog/$catalog/namespaces/$namespace/tables/$table/')({
  component: Columns,
})

function Columns() {
  const { project, catalog, namespace, table: name } = Route.useParams()
  const { data: table } = useSuspenseQuery(tableQuery(project, catalog, fromNamespaceParam(namespace), name))

  return (
    <Table>
      <TableHead>
        <TableRow>
          <TableColumnHeader>Name</TableColumnHeader>
          <TableColumnHeader>Type</TableColumnHeader>
          <TableColumnHeader>Required</TableColumnHeader>
          <TableColumnHeader>Description</TableColumnHeader>
        </TableRow>
      </TableHead>
      <TableBody>
        {table.columns.map((column) => (
          <TableRow key={column.name}>
            <TableRowHeader>{column.name}</TableRowHeader>
            <TableCell>{column.type}</TableCell>
            <TableCell>{column.required ? 'Yes' : 'No'}</TableCell>
            <TableCell>{column.doc || '-'}</TableCell>
          </TableRow>
        ))}
      </TableBody>
    </Table>
  )
}
