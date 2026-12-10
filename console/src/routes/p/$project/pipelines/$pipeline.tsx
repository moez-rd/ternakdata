import { useQuery, useSuspenseQuery } from '@tanstack/react-query'
import { createFileRoute, Link, notFound, useNavigate } from '@tanstack/react-router'
import { useState, type FormEvent } from 'react'
import {
  ApiError,
  type Pipeline,
  type PipelineSource,
  type PipelineTable,
  type RestResource,
} from '../../../../api/client'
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
import { Button } from '../../../../components/Button'
import { Card } from '../../../../components/Card'
import { DeleteForm } from '../../../../components/DeleteForm'
import { Details } from '../../../../components/Details'
import { DisplayNameForm } from '../../../../components/DisplayNameForm'
import { ErrorMessage } from '../../../../components/ErrorMessage'
import { FullRefreshNotice } from '../../../../components/FullRefreshNotice'
import { Icon } from '../../../../components/Icon'
import { NoOrchestrator } from '../../../../components/NoOrchestrator'
import { ResourceEditor } from '../../../../components/ResourceEditor'
import { RunLog } from '../../../../components/RunLog'
import { RunOrigin } from '../../../../components/RunOrigin'
import { RunStatusCell } from '../../../../components/RunStatusCell'
import { TablePicker } from '../../../../components/TablePicker'
import { formatDateTime, formatDuration } from '../../../../lib/format'
import { resourceProblem } from '../../../../lib/resources'
import { sourceNames, tableProblem } from '../../../../lib/tables'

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
  const source = pipeline.source
  const into = `${pipeline.catalog}.${pipeline.namespace}`

  return (
    <>
      <Card>
        <h2>{pipeline.display_name}</h2>
        <Details>
          <dt>From</dt>
          <dd>
            <Link
              to="/p/$project/connections/$connection"
              params={{ project: projectSlug, connection: pipeline.connection }}
            >
              {pipeline.connection}
            </Link>
            {source.kind === 'postgres' ? (
              <>
                , schema <code>{source.db_schema}</code>
              </>
            ) : (
              ', a REST API'
            )}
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
        </Details>
        {source.kind === 'postgres' ? (
          <TablesTable into={into} tables={source.tables} />
        ) : (
          <ResourcesTable into={into} resources={source.resources} />
        )}
      </Card>
      <RunsCard projectSlug={projectSlug} pipeline={pipeline} />
      {canManage && (
        <>
          <SourceForm projectSlug={projectSlug} pipeline={pipeline} />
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

function TablesTable({ into, tables }: { into: string; tables: PipelineTable[] }) {
  return (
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
        {tables.map((table) => (
          <tr key={table.name}>
            <td>
              <code>
                {into}.{table.name}
              </code>
            </td>
            <td>{MODE_LABELS[table.mode]}</td>
            <td>{table.primary_key.length > 0 ? table.primary_key.join(', ') : '—'}</td>
            <td>{table.cursor ?? '—'}</td>
          </tr>
        ))}
      </tbody>
    </table>
  )
}

function ResourcesTable({ into, resources }: { into: string; resources: RestResource[] }) {
  return (
    <table>
      <thead>
        <tr>
          <th>Table</th>
          <th>Path</th>
          <th>Mode</th>
          <th>Primary key</th>
          <th>Cursor</th>
        </tr>
      </thead>
      <tbody>
        {resources.map((resource) => (
          <tr key={resource.name}>
            <td>
              <code>
                {into}.{resource.name}
              </code>
            </td>
            <td>
              <code className="wrap-anywhere">{resource.path}</code>
            </td>
            <td>{MODE_LABELS[resource.mode]}</td>
            <td>{resource.primary_key.length > 0 ? resource.primary_key.join(', ') : '—'}</td>
            <td>
              {resource.cursor ? (
                <>
                  {resource.cursor.field} as <code>{resource.cursor.param}</code>
                </>
              ) : (
                '—'
              )}
            </td>
          </tr>
        ))}
      </tbody>
    </table>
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
  const allNames = sourceNames(pipeline.source)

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
    <Card>
      <h2>Runs</h2>
      <div className="mb-2 flex items-center gap-4">
        <Button
          type="button"
          disabled={start.isPending || waiting}
          onClick={() => start.mutate(undefined, { onSuccess: () => setPicked(null) })}
        >
          <Icon name="play" />
          {waiting ? 'Queued…' : 'Run now'}
        </Button>
        {refreshing === null && (
          <Button
            type="button"
            variant="quiet"
            disabled={start.isPending || waiting}
            onClick={() => setRefreshing(allNames)}
          >
            <Icon name="refresh" />
            Full refresh…
          </Button>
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
              <label key={name} className="flex-row items-center gap-2">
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
          <p className="text-muted">Not run yet.</p>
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
                <tr key={run.id} className={run.id === shown?.id ? 'bg-bg' : undefined}>
                  <td>
                    <RunStatusCell
                      run={run}
                      onCancel={(runId) => cancel.mutate(runId)}
                      cancelling={cancel.isPending}
                    />
                  </td>
                  <td>
                    <Button
                      type="button"
                      variant="link"
                      onClick={() => setPicked(run.id)}
                    >
                      {formatDateTime(run.started_at ?? run.created_at)}
                    </Button>
                    <RunOrigin project={projectSlug} run={run} />
                  </td>
                  <td>
                    {run.started_at && run.finished_at
                      ? formatDuration(run.started_at, run.finished_at)
                      : '—'}
                  </td>
                  <td>
                    {run.tables?.map((table) => `${table.name} ${table.rows}`).join(', ')}
                    {run.error && <span className="text-danger">{run.error}</span>}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        ))}
      {shown && <RunLog project={projectSlug} run={shown} />}
    </Card>
  )
}

/** Changes what the pipeline copies: its tables, or its REST API's resources. */
function SourceForm({ projectSlug, pipeline }: { projectSlug: string; pipeline: Pipeline }) {
  const update = useUpdatePipeline(projectSlug, pipeline.slug)
  const [source, setSource] = useState<PipelineSource>(pipeline.source)
  // Reading the source needs the connection: only when asked, not on every visit.
  const [editing, setEditing] = useState(false)
  const noun = source.kind === 'postgres' ? 'tables' : 'resources'
  const incomplete =
    source.kind === 'postgres'
      ? source.tables.length === 0 || source.tables.some((t) => tableProblem(t) !== null)
      : source.resources.length === 0 ||
        source.resources.some((r) => resourceProblem(r, source.resources) !== null)

  function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    update.mutate({ source }, { onSuccess: () => setEditing(false) })
  }

  return (
    <Card as="form" onSubmit={onSubmit}>
      <h2>{source.kind === 'postgres' ? 'Tables to copy' : 'Resources to copy'}</h2>
      {editing ? (
        <>
          {source.kind === 'postgres' ? (
            <TablePicker
              projectSlug={projectSlug}
              connection={pipeline.connection}
              schema={source.db_schema}
              value={source.tables}
              onChange={(tables) => setSource({ ...source, tables })}
            />
          ) : (
            <ResourceEditor
              projectSlug={projectSlug}
              connection={pipeline.connection}
              value={source.resources}
              onChange={(resources) => setSource({ ...source, resources })}
            />
          )}
          <ErrorMessage error={update.error} />
          <div className="mb-2 flex items-center gap-4">
            <Button type="submit" disabled={update.isPending || incomplete}>
              {update.isPending ? 'Saving…' : `Save ${noun}`}
            </Button>
            <Button
              type="button"
              variant="quiet"
              onClick={() => {
                setSource(pipeline.source)
                setEditing(false)
              }}
            >
              Cancel
            </Button>
          </div>
        </>
      ) : (
        <>
          <p className="text-muted">
            Add or remove {noun}, or change how they are copied. A table that changes mode keeps
            what it holds; the next run writes to it in the new way.
          </p>
          <Button type="button" onClick={() => setEditing(true)}>
            Change {noun}
          </Button>
        </>
      )}
    </Card>
  )
}


function PipelineNotFound() {
  const { project: projectSlug, pipeline: slug } = Route.useParams()

  return (
    <Card>
      <h2>Pipeline not found</h2>
      <p>
        There is no pipeline with the slug <code>{slug}</code> in this project.
      </p>
      <Link to="/p/$project/pipelines" params={{ project: projectSlug }}>
        Back to pipelines
      </Link>
    </Card>
  )
}
