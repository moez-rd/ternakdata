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
  useCancelRun,
  useStartRun,
  useUpdatePipeline,
} from '../../../../api/pipelines'
import { isQueued } from '../../../../api/runs'
import { DeleteForm } from '../../../../components/DeleteForm'
import { DisplayNameForm } from '../../../../components/DisplayNameForm'
import { ErrorMessage } from '../../../../components/ErrorMessage'
import { FullRefreshNotice } from '../../../../components/FullRefreshNotice'
import { NoOrchestrator } from '../../../../components/NoOrchestrator'
import { RunLog } from '../../../../components/RunLog'
import { RunOrigin } from '../../../../components/RunOrigin'
import { RunStatusCell } from '../../../../components/RunStatusCell'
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
      <RunsCard projectSlug={projectSlug} pipeline={pipeline} />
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

function RunsCard({ projectSlug, pipeline }: { projectSlug: string; pipeline: Pipeline }) {
  const slug = pipeline.slug
  // Not in the loader: the page shows without waiting for the history.
  const runs = useQuery(runsQuery(projectSlug, slug))
  const start = useStartRun(projectSlug, slug)
  const cancel = useCancelRun(projectSlug, slug)
  // One run may wait while another runs: no more until it has started.
  const waiting = runs.data?.some(isQueued) ?? false
  // The run whose log is shown: the one picked, or else the latest.
  const [picked, setPicked] = useState<string | null>(null)
  const shown = runs.data?.find((run) => run.id === picked) ?? runs.data?.[0]
  // Asking which tables to start over, before a full refresh.
  const [refreshing, setRefreshing] = useState<string[] | null>(null)
  const allNames = pipeline.tables.map((table) => table.name)

  function startFullRefresh(tables: string[]) {
    start.mutate(
      {
        full_refresh: true,
        // All of them: the run follows the pipeline's tables as they are when it starts.
        tables: tables.length === allNames.length ? null : tables,
      },
      {
        onSuccess: () => {
          setRefreshing(null)
          setPicked(null)
        },
      },
    )
  }

  return (
    <section className="card">
      <h2>Runs</h2>
      <div className="actions">
        <button
          type="button"
          disabled={start.isPending || waiting}
          onClick={() => start.mutate(undefined, { onSuccess: () => setPicked(null) })}
        >
          {waiting ? 'Queued…' : 'Run now'}
        </button>
        {refreshing === null && (
          <button
            type="button"
            className="button-quiet"
            disabled={start.isPending || waiting}
            onClick={() => setRefreshing(allNames)}
          >
            Full refresh…
          </button>
        )}
        <ErrorMessage error={start.error} />
        <ErrorMessage error={cancel.error} />
      </div>
      <NoOrchestrator when={waiting} />
      {refreshing !== null && (
        <FullRefreshNotice
          disabled={start.isPending || waiting || refreshing.length === 0}
          onStart={() => startFullRefresh(refreshing)}
          onCancel={() => setRefreshing(null)}
        >
          <p>
            A full refresh empties the tables you pick, forgets how far earlier runs got,
            and copies every row again. Use it when a table has drifted from the source, such
            as after rows were deleted there. The tables keep their history.
          </p>
          <fieldset>
            {allNames.map((name) => (
              <label key={name} className="checkbox">
                <input
                  type="checkbox"
                  checked={refreshing.includes(name)}
                  onChange={(event) =>
                    setRefreshing(
                      event.target.checked
                        ? allNames.filter((n) => n === name || refreshing.includes(n))
                        : refreshing.filter((n) => n !== name),
                    )
                  }
                />
                <code>{name}</code>
              </label>
            ))}
          </fieldset>
        </FullRefreshNotice>
      )}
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
                <tr key={run.id} className={run.id === shown?.id ? 'selected' : undefined}>
                  <td>
                    <RunStatusCell
                      run={run}
                      onCancel={(runId) => cancel.mutate(runId)}
                      cancelling={cancel.isPending}
                    />
                  </td>
                  <td>
                    <button
                      type="button"
                      className="button-link"
                      onClick={() => setPicked(run.id)}
                    >
                      {formatDateTime(run.started_at ?? run.created_at)}
                    </button>
                    <RunOrigin project={projectSlug} run={run} />
                  </td>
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
      {shown && (
        <RunLog target={{ kind: 'pipeline', project: projectSlug, slug }} run={shown} />
      )}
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
