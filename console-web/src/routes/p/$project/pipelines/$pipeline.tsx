import { useQuery, useSuspenseQuery } from '@tanstack/react-query'
import { createFileRoute, Link, notFound, useNavigate } from '@tanstack/react-router'
import { useState, type FormEvent } from 'react'
import { ApiError, type Pipeline } from '../../../../api/client'
import { useCanManageProject } from '../../../../api/members'
import {
  pipelineQuery,
  runsQuery,
  useDeletePipeline,
  useRenamePipeline,
  useStartRun,
  useUpdatePipeline,
} from '../../../../api/pipelines'
import { isActive } from '../../../../api/runs'
import { DeleteForm } from '../../../../components/DeleteForm'
import { DisplayNameForm } from '../../../../components/DisplayNameForm'
import { ErrorMessage } from '../../../../components/ErrorMessage'
import { StatusBadge } from '../../../../components/StatusBadge'
import { TablePicker } from '../../../../components/TablePicker'
import { formatDateTime, formatDuration } from '../../../../lib/format'
import { tableProblem } from '../../../../lib/tables'

export const Route = createFileRoute('/p/$project/pipelines/$pipeline')({
  loader: async ({ context, params }) => {
    try {
      await context.queryClient.ensureQueryData(pipelineQuery(params.project, params.pipeline))
    } catch (error) {
      if (error instanceof ApiError && error.status === 404) {
        throw notFound()
      }
      throw error
    }
  },
  notFoundComponent: PipelineNotFound,
  component: PipelinePage,
})

const MODE_LABELS = {
  replace: 'replace: copied whole',
  append: 'append: rows added',
  merge: 'merge: changes upserted',
}

function PipelinePage() {
  const { project: projectSlug, pipeline: slug } = Route.useParams()
  const { data: pipeline } = useSuspenseQuery(pipelineQuery(projectSlug, slug))
  const navigate = useNavigate()
  const rename = useRenamePipeline(projectSlug, slug)
  const remove = useDeletePipeline(projectSlug, slug)
  const canManage = useCanManageProject(projectSlug)

  return (
    <>
      <section className="card">
        <h2>{pipeline.display_name}</h2>
        <dl className="details">
          <dt>From</dt>
          <dd>
            <Link
              to="/p/$project/connections/$connection"
              params={{ project: projectSlug, connection: pipeline.connection }}
            >
              {pipeline.connection}
            </Link>
            , schema <code>{pipeline.source_schema}</code>
          </dd>
          <dt>Into</dt>
          <dd>
            <code>
              {pipeline.catalog}.{pipeline.namespace}
            </code>
          </dd>
          <dt>Created</dt>
          <dd>{formatDateTime(pipeline.created_at)}</dd>
          <dt>Updated</dt>
          <dd>{formatDateTime(pipeline.updated_at)}</dd>
        </dl>
        <table>
          <thead>
            <tr>
              <th>Table</th>
              <th>Mode</th>
              <th>Primary key</th>
              <th>Cursor</th>
            </tr>
          </thead>
          <tbody>
            {pipeline.tables.map((table) => (
              <tr key={table.name}>
                <td>
                  <code>
                    {pipeline.catalog}.{pipeline.namespace}.{table.name}
                  </code>
                </td>
                <td>{MODE_LABELS[table.mode]}</td>
                <td>{table.primary_key.length > 0 ? table.primary_key.join(', ') : '—'}</td>
                <td>{table.cursor ?? '—'}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </section>
      <RunsCard projectSlug={projectSlug} slug={slug} />
      {canManage && (
        <>
          <TablesForm projectSlug={projectSlug} pipeline={pipeline} />
          <DisplayNameForm displayName={pipeline.display_name} rename={rename} />
          <DeleteForm
            noun="pipeline"
            slug={slug}
            remove={remove}
            onDeleted={() =>
              navigate({ to: '/p/$project/pipelines', params: { project: projectSlug } })
            }
          >
            <p>
              This deletes the pipeline and the history of its runs. The tables it wrote stay
              in the catalog.
            </p>
          </DeleteForm>
        </>
      )}
    </>
  )
}

function RunsCard({ projectSlug, slug }: { projectSlug: string; slug: string }) {
  // Not in the loader: the page shows without waiting for the history.
  const runs = useQuery(runsQuery(projectSlug, slug))
  const start = useStartRun(projectSlug, slug)
  const running = runs.data?.some(isActive) ?? false

  return (
    <section className="card">
      <h2>Runs</h2>
      <div className="actions">
        <button
          type="button"
          disabled={start.isPending || running}
          onClick={() => start.mutate()}
        >
          {running ? 'Running…' : 'Run now'}
        </button>
        <ErrorMessage error={start.error} />
      </div>
      <ErrorMessage error={runs.error} />
      {runs.data &&
        (runs.data.length === 0 ? (
          <p className="muted">Not run yet.</p>
        ) : (
          <table>
            <thead>
              <tr>
                <th>Status</th>
                <th>Started</th>
                <th>Took</th>
                <th>Rows written</th>
              </tr>
            </thead>
            <tbody>
              {runs.data.map((run) => (
                <tr key={run.id}>
                  <td>
                    <StatusBadge status={run.status} />
                  </td>
                  <td>{formatDateTime(run.started_at ?? run.created_at)}</td>
                  <td>
                    {run.started_at && run.finished_at
                      ? formatDuration(run.started_at, run.finished_at)
                      : '—'}
                  </td>
                  <td>
                    {run.tables?.map((table) => `${table.name} ${table.rows}`).join(', ')}
                    {run.error && <span className="error">{run.error}</span>}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        ))}
    </section>
  )
}

function TablesForm({ projectSlug, pipeline }: { projectSlug: string; pipeline: Pipeline }) {
  const update = useUpdatePipeline(projectSlug, pipeline.slug)
  const [tables, setTables] = useState(pipeline.tables)
  // Reading the source needs the connection: only when asked, not on every visit.
  const [editing, setEditing] = useState(false)
  const problems = tables.some((table) => tableProblem(table) !== null)

  function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    update.mutate({ tables }, { onSuccess: () => setEditing(false) })
  }

  return (
    <form className="card" onSubmit={onSubmit}>
      <h2>Tables to copy</h2>
      {editing ? (
        <>
          <TablePicker
            projectSlug={projectSlug}
            connection={pipeline.connection}
            schema={pipeline.source_schema}
            value={tables}
            onChange={setTables}
          />
          <ErrorMessage error={update.error} />
          <div className="actions">
            <button
              type="submit"
              disabled={update.isPending || tables.length === 0 || problems}
            >
              {update.isPending ? 'Saving…' : 'Save tables'}
            </button>
            <button
              type="button"
              className="button-quiet"
              onClick={() => {
                setTables(pipeline.tables)
                setEditing(false)
              }}
            >
              Cancel
            </button>
          </div>
        </>
      ) : (
        <>
          <p className="muted">
            Add or remove tables, or change how they are copied. A table that changes mode
            keeps what it holds; the next run writes to it in the new way.
          </p>
          <button type="button" onClick={() => setEditing(true)}>
            Change tables
          </button>
        </>
      )}
    </form>
  )
}

function PipelineNotFound() {
  const { project: projectSlug, pipeline: slug } = Route.useParams()

  return (
    <section className="card">
      <h2>Pipeline not found</h2>
      <p>
        There is no pipeline with the slug <code>{slug}</code> in this project.
      </p>
      <Link to="/p/$project/pipelines" params={{ project: projectSlug }}>
        Back to pipelines
      </Link>
    </section>
  )
}
