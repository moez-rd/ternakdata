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
import { jobQuery } from '@/features/jobs/api'
import { JobWhat } from '@/features/jobs/JobWhat'
import { TriggersTable } from '@/features/jobs/TriggersTable'
import { typeLabel } from '@/features/sharing/endpoints'

export const Route = createFileRoute('/p/$project/jobs/$job/')({
  component: JobOverview,
})

function JobOverview() {
  const { project, job: id } = Route.useParams()
  const { data: job } = useSuspenseQuery(jobQuery(project, id))
  const parameters = Array.isArray(job.parameters) ? job.parameters : []

  return (
    <>
      <JobWhat project={project} job={job} />
      {parameters.length > 0 && (
        <section className="flex flex-col gap-3">
          <h2 className="m-0">Parameters</h2>
          <Table>
            <TableHead>
              <TableRow>
                <TableColumnHeader>Name</TableColumnHeader>
                <TableColumnHeader>Type</TableColumnHeader>
                <TableColumnHeader>Value</TableColumnHeader>
              </TableRow>
            </TableHead>
            <TableBody>
              {parameters.map(({ name, type, value }) => (
                <TableRow key={name}>
                  <TableRowHeader>{name}</TableRowHeader>
                  <TableCell>{typeLabel(type)}</TableCell>
                  <TableCell className="wrap-anywhere">
                    {value === '' ? <span className="text-muted">empty</span> : String(value)}
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </section>
      )}
      <section className="flex flex-col gap-3">
        <h2 className="m-0">When it runs</h2>
        <TriggersTable project={project} job={job} />
      </section>
    </>
  )
}
