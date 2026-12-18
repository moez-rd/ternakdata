import { useQuery, useSuspenseQuery } from '@tanstack/react-query'
import { createFileRoute, Link, notFound, useNavigate } from '@tanstack/react-router'
import { useState, type FormEvent } from 'react'
import { ApiError, type Connector, type Ingestion, type IngestionSource } from '@/api/client'
import { connectorsQuery, useConnector } from '@/features/connections/api'
import { useCanManageProject } from '@/features/projects/api'
import {
  ingestionQuery,
  runsQuery,
  useDeleteIngestion,
  useRenameIngestion,
  useCancelRun,
  useStartRun,
  useUpdateIngestion,
} from '@/features/ingestions/api'
import { isQueued } from '@/features/runs/api'
import { Button } from '@/components/ui/Button'
import { Card } from '@/components/ui/Card'
import { Checkbox } from '@/components/ui/Checkbox'
import { DeleteForm } from '@/components/DeleteForm'
import { Details } from '@/components/ui/Details'
import { DisplayNameForm } from '@/components/DisplayNameForm'
import { ErrorMessage } from '@/components/ErrorMessage'
import { FullRefreshNotice } from '@/features/ingestions/FullRefreshNotice'
import { Icon } from '@/components/Icon'
import { NoOrchestrator } from '@/features/runs/NoOrchestrator'
import { RunLog } from '@/features/runs/RunLog'
import { RunOrigin } from '@/features/runs/RunOrigin'
import { RunStatusCell } from '@/features/runs/RunStatusCell'
import { ItemsTable, SourceDetails, SourceFields } from '@/features/ingestions/SourceFields'
import { formatDateTime, formatDuration } from '@/lib/format'
import { titleOf, type JsonSchema, type Values } from '@/lib/jsonSchema'
import { ingestionResult } from '@/features/runs/runs'
import { sourceProblem } from '@/features/ingestions/sources'

export const Route = createFileRoute('/p/$project/ingestions/$ingestion')({
  loader: async ({ context, params }) => {
    try {
      await Promise.all([
        context.queryClient.ensureQueryData(ingestionQuery(params.project, params.ingestion)),
        context.queryClient.ensureQueryData(connectorsQuery),
      ])
    } catch (error) {
      if (error instanceof ApiError && error.status === 404) {
        throw notFound()
      }
      throw error
    }
  },
  notFoundComponent: IngestionNotFound,
  component: IngestionPage,
})

function IngestionPage() {
  const { project: projectSlug, ingestion: slug } = Route.useParams()
  const { data: ingestion } = useSuspenseQuery(ingestionQuery(projectSlug, slug))
  const navigate = useNavigate()
  const rename = useRenameIngestion(projectSlug, slug)
  const remove = useDeleteIngestion(projectSlug, slug)
  const canManage = useCanManageProject(projectSlug)
  const connector = useConnector(ingestion.source.kind)
  const source = ingestion.source as Values
  const into = `${ingestion.catalog}.${ingestion.namespace}`

  return (
    <>
      <Card>
        <h2>{ingestion.display_name}</h2>
        <Details>
          <dt>From</dt>
          <dd>
            <Link
              to="/p/$project/connections/$connection"
              params={{ project: projectSlug, connection: ingestion.connection }}
            >
              {ingestion.connection}
            </Link>
            {' '}
            ({connector.title})
          </dd>
          <SourceDetails connector={connector} source={source} />
          <dt>Into</dt>
          <dd>
            <code>
              {ingestion.catalog}.{ingestion.namespace}
            </code>
          </dd>
          <dt>Created</dt>
          <dd>{formatDateTime(ingestion.created_at)}</dd>
          <dt>Updated</dt>
          <dd>{formatDateTime(ingestion.updated_at)}</dd>
        </Details>
        <ItemsTable connector={connector} source={source} into={into} />
      </Card>
      <RunsCard projectSlug={projectSlug} ingestion={ingestion} />
      {canManage && (
        <>
          <SourceForm projectSlug={projectSlug} ingestion={ingestion} connector={connector} />
          <DisplayNameForm displayName={ingestion.display_name} rename={rename} />
          <DeleteForm
            noun="ingestion"
            slug={slug}
            remove={remove}
            onDeleted={() =>
              navigate({ to: '/p/$project/ingestions', params: { project: projectSlug } })
            }
          >
            <p>
              This deletes the ingestion and the history of its runs. The tables it wrote stay
              in the catalog.
            </p>
          </DeleteForm>
        </>
      )}
    </>
  )
}

function RunsCard({ projectSlug, ingestion }: { projectSlug: string; ingestion: Ingestion }) {
  const slug = ingestion.slug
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
  const allNames = ingestion.tables

  function startFullRefresh(tables: string[]) {
    start.mutate(
      {
        full_refresh: true,
        // All of them: the run follows the ingestion's tables as they are when it starts.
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
        <Button
          type="button"
          variant="quiet"
          disabled={start.isPending || waiting}
          onClick={() => setRefreshing(allNames)}
        >
          <Icon name="refresh" />
          Full refresh…
        </Button>
        <ErrorMessage error={start.error} />
        <ErrorMessage error={cancel.error} />
      </div>
      <NoOrchestrator when={waiting} />
      <FullRefreshNotice
        open={refreshing !== null}
        disabled={start.isPending || waiting || (refreshing?.length ?? 0) === 0}
        onStart={() => refreshing && startFullRefresh(refreshing)}
        onCancel={() => setRefreshing(null)}
      >
        <p>
          A full refresh empties the tables you pick, forgets how far earlier runs got,
          and copies every row again. Use it when a table has drifted from the source, such
          as after rows were deleted there. The tables keep their history.
        </p>
        {refreshing !== null && (
          <fieldset>
            {allNames.map((name) => (
              <Checkbox
                key={name}
                checked={refreshing.includes(name)}
                onCheckedChange={(checked) =>
                  setRefreshing(
                    checked
                      ? allNames.filter((n) => n === name || refreshing.includes(n))
                      : refreshing.filter((n) => n !== name),
                  )
                }
              >
                <code>{name}</code>
              </Checkbox>
            ))}
          </fieldset>
        )}
      </FullRefreshNotice>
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
                    {ingestionResult(run)?.tables.map((table) => `${table.name} ${table.rows}`).join(', ')}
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

/** Changes what the ingestion copies: its items (tables, resources) and how. */
function SourceForm({
  projectSlug,
  ingestion,
  connector,
}: {
  projectSlug: string
  ingestion: Ingestion
  connector: Connector
}) {
  const update = useUpdateIngestion(projectSlug, ingestion.slug)
  const { kind, ...saved } = ingestion.source
  const [source, setSource] = useState<Values>(saved)
  // Reading the source needs the connection: only when asked, not on every visit.
  const [editing, setEditing] = useState(false)
  const schema = connector.source_schema as JsonSchema
  const noun = titleOf(
    connector.source_items,
    schema.properties?.[connector.source_items] ?? {},
  ).toLowerCase()
  const problem = sourceProblem(connector, source)

  function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    update.mutate(
      { source: { ...source, kind } as IngestionSource },
      { onSuccess: () => setEditing(false) },
    )
  }

  return (
    <Card as="form" onSubmit={onSubmit}>
      <h2>Change what it copies</h2>
      {editing ? (
        <>
          <SourceFields
            connector={connector}
            projectSlug={projectSlug}
            connection={ingestion.connection}
            source={source}
            onChange={setSource}
          />
          <ErrorMessage error={update.error} />
          <div className="mb-2 flex items-center gap-4">
            <Button type="submit" disabled={update.isPending || problem !== null}>
              {update.isPending ? 'Saving…' : `Save ${noun}`}
            </Button>
            {problem && <span className="text-muted">To save: {problem}.</span>}
            <Button
              type="button"
              variant="quiet"
              onClick={() => {
                setSource(saved)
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


function IngestionNotFound() {
  const { project: projectSlug, ingestion: slug } = Route.useParams()

  return (
    <Card>
      <h2>Ingestion not found</h2>
      <p>
        There is no ingestion with the slug <code>{slug}</code> in this project.
      </p>
      <Link to="/p/$project/ingestions" params={{ project: projectSlug }}>
        Back to ingestions
      </Link>
    </Card>
  )
}
