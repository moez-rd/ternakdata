import { useQuery, useSuspenseQuery } from '@tanstack/react-query'
import { createFileRoute, Link, notFound, useNavigate } from '@tanstack/react-router'
import { useState, type FormEvent } from 'react'
import { catalogsQuery } from '../../../../api/catalogs'
import { ApiError, type Run, type Transformation } from '../../../../api/client'
import { useCanManageProject } from '../../../../api/members'
import { isActive } from '../../../../api/runs'
import {
  transformationQuery,
  transformationRunsQuery,
  useDeleteTransformation,
  useRenameTransformation,
  useStartTransformationRun,
  useUpdateTransformation,
} from '../../../../api/transformations'
import { DeleteForm } from '../../../../components/DeleteForm'
import { DisplayNameForm } from '../../../../components/DisplayNameForm'
import { ErrorMessage } from '../../../../components/ErrorMessage'
import { RepositoryFields, type Repository } from '../../../../components/RepositoryFields'
import { StatusBadge } from '../../../../components/StatusBadge'
import { formatDateTime, formatDuration } from '../../../../lib/format'

export const Route = createFileRoute('/p/$project/transformations/$transformation')({
  loader: async ({ context, params }) => {
    try {
      await context.queryClient.ensureQueryData(
        transformationQuery(params.project, params.transformation),
      )
    } catch (error) {
      if (error instanceof ApiError && error.status === 404) {
        throw notFound()
      }
      throw error
    }
  },
  notFoundComponent: TransformationNotFound,
  component: TransformationPage,
})

function TransformationPage() {
  const { project: projectSlug, transformation: slug } = Route.useParams()
  const { data: transformation } = useSuspenseQuery(transformationQuery(projectSlug, slug))
  const navigate = useNavigate()
  const rename = useRenameTransformation(projectSlug, slug)
  const remove = useDeleteTransformation(projectSlug, slug)
  const canManage = useCanManageProject(projectSlug)

  return (
    <>
      <section className="card">
        <h2>{transformation.display_name}</h2>
        <dl className="details">
          <dt>Repository</dt>
          <dd>
            <code>{transformation.repository_url}</code>
            {transformation.has_git_token && <span className="muted"> (with a token)</span>}
          </dd>
          <dt>Branch or tag</dt>
          <dd>
            <code>{transformation.ref}</code>
          </dd>
          <dt>Folder</dt>
          <dd>
            {transformation.subdirectory ? (
              <code>{transformation.subdirectory}</code>
            ) : (
              "the repository's root"
            )}
          </dd>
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
        </dl>
      </section>
      <RunsCard projectSlug={projectSlug} slug={slug} />
      {canManage && (
        <>
          <SettingsForm projectSlug={projectSlug} transformation={transformation} />
          <DisplayNameForm displayName={transformation.display_name} rename={rename} />
          <DeleteForm
            noun="transformation"
            slug={slug}
            remove={remove}
            onDeleted={() =>
              navigate({ to: '/p/$project/transformations', params: { project: projectSlug } })
            }
          >
            <p>
              This deletes the transformation and the history of its runs. The tables and
              views it built stay in the catalog.
            </p>
          </DeleteForm>
        </>
      )}
    </>
  )
}

function RunsCard({ projectSlug, slug }: { projectSlug: string; slug: string }) {
  // Not in the loader: the page shows without waiting for the history.
  const runs = useQuery(transformationRunsQuery(projectSlug, slug))
  const start = useStartTransformationRun(projectSlug, slug)
  const running = runs.data?.some(isActive) ?? false
  // The run whose nodes are shown: the one picked, or else the latest.
  const [picked, setPicked] = useState<string | null>(null)
  const shown = runs.data?.find((run) => run.id === picked) ?? runs.data?.[0]

  return (
    <section className="card">
      <h2>Runs</h2>
      <div className="actions">
        <button
          type="button"
          disabled={start.isPending || running}
          onClick={() => start.mutate(undefined, { onSuccess: () => setPicked(null) })}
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
                <th>Commit</th>
                <th>Nodes</th>
              </tr>
            </thead>
            <tbody>
              {runs.data.map((run) => (
                <tr key={run.id} className={run.id === shown?.id ? 'selected' : undefined}>
                  <td>
                    <StatusBadge status={run.status} />
                  </td>
                  <td>
                    <button
                      type="button"
                      className="button-link"
                      onClick={() => setPicked(run.id)}
                    >
                      {formatDateTime(run.started_at ?? run.created_at)}
                    </button>
                  </td>
                  <td>
                    {run.started_at && run.finished_at
                      ? formatDuration(run.started_at, run.finished_at)
                      : '—'}
                  </td>
                  <td>{run.commit_sha ? <code>{run.commit_sha.slice(0, 7)}</code> : '—'}</td>
                  <td>
                    {nodeSummary(run)}
                    {run.error && <span className="error">{run.error}</span>}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        ))}
      {shown && <NodesTable run={shown} />}
    </section>
  )
}

/** "12 succeeded, 1 failed, 3 skipped": how many nodes went how. */
function nodeSummary(run: Run): string {
  if (!run.nodes || run.nodes.length === 0) {
    return ''
  }
  const counts = new Map<string, number>()
  for (const node of run.nodes) {
    counts.set(node.status, (counts.get(node.status) ?? 0) + 1)
  }
  const words = { success: 'succeeded', warn: 'warned', error: 'failed', skipped: 'skipped' }
  return Object.entries(words)
    .filter(([status]) => counts.has(status))
    .map(([status, word]) => `${counts.get(status)} ${word}`)
    .join(', ')
}

function NodesTable({ run }: { run: Run }) {
  if (!run.nodes || run.nodes.length === 0) {
    return null
  }
  return (
    <>
      <h3 className="wrap">
        Nodes of the run of {formatDateTime(run.started_at ?? run.created_at)}
        {run.commit_sha && (
          <>
            , commit <code>{run.commit_sha}</code>
          </>
        )}
      </h3>
      <table>
        <thead>
          <tr>
            <th>Node</th>
            <th>Kind</th>
            <th>Status</th>
            <th>Took</th>
            <th>Wrote</th>
          </tr>
        </thead>
        <tbody>
          {run.nodes.map((node) => (
            <tr key={`${node.kind}.${node.name}`}>
              <td className="wrap">
                {node.name}
                {node.message && <span className="error">{node.message}</span>}
              </td>
              <td>{node.kind}</td>
              <td>
                <StatusBadge status={node.status} />
              </td>
              <td className="nowrap">{node.seconds.toFixed(1)} s</td>
              <td className="wrap">{node.relation ? <code>{node.relation}</code> : '—'}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </>
  )
}

/** A SQL identifier, as the API accepts for namespaces. */
const IDENTIFIER_PATTERN = '[A-Za-z_][A-Za-z0-9_]*'

function SettingsForm({
  projectSlug,
  transformation,
}: {
  projectSlug: string
  transformation: Transformation
}) {
  const update = useUpdateTransformation(projectSlug, transformation.slug)
  const { data: catalogs } = useQuery(catalogsQuery(projectSlug))
  const activeCatalogs = (catalogs ?? []).filter((catalog) => catalog.status === 'active')
  const initial = (): Repository => ({
    repository_url: transformation.repository_url,
    ref: transformation.ref,
    subdirectory: transformation.subdirectory,
    git_username: transformation.git_username ?? '',
    git_token: '',
  })
  const [repository, setRepository] = useState(initial)
  const [removeToken, setRemoveToken] = useState(false)
  const [catalog, setCatalog] = useState(transformation.catalog)
  const [namespace, setNamespace] = useState(transformation.namespace)
  const [editing, setEditing] = useState(false)
  const newRepository = repository.repository_url !== transformation.repository_url

  function reset() {
    setRepository(initial())
    setRemoveToken(false)
    setCatalog(transformation.catalog)
    setNamespace(transformation.namespace)
    setEditing(false)
  }

  function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    update.mutate(
      {
        repository_url: repository.repository_url,
        ref: repository.ref,
        subdirectory: repository.subdirectory,
        // Empty removes the user name; the token stays unless replaced or removed.
        git_username: repository.git_username,
        git_token: removeToken ? '' : repository.git_token || null,
        catalog,
        namespace,
      },
      { onSuccess: () => setEditing(false) },
    )
  }

  if (!editing) {
    return (
      <section className="card">
        <h2>Settings</h2>
        <p className="muted">
          Change the repository, the branch, the folder, the token or where models are
          written. Tables and views already built stay where they are.
        </p>
        <button type="button" onClick={() => setEditing(true)}>
          Change settings
        </button>
      </section>
    )
  }

  return (
    <form className="card" onSubmit={onSubmit}>
      <h2>Settings</h2>
      <RepositoryFields
        value={repository}
        onChange={setRepository}
        hasSavedToken={transformation.has_git_token && !newRepository && !removeToken}
      />
      {transformation.has_git_token &&
        (newRepository ? (
          <p className="notice">
            The saved token is removed with a new repository URL: enter one for the new
            repository if it needs it.
          </p>
        ) : (
          <label className="checkbox">
            <input
              type="checkbox"
              checked={removeToken}
              onChange={(event) => setRemoveToken(event.target.checked)}
            />
            Remove the saved token
          </label>
        ))}
      <label>
        Into catalog
        <select value={catalog} onChange={(event) => setCatalog(event.target.value)}>
          {activeCatalogs.map((c) => (
            <option key={c.slug} value={c.slug}>
              {c.display_name} ({c.slug})
            </option>
          ))}
        </select>
      </label>
      <label>
        Default namespace
        <input
          required
          pattern={IDENTIFIER_PATTERN}
          maxLength={63}
          value={namespace}
          onChange={(event) => setNamespace(event.target.value)}
        />
      </label>
      <ErrorMessage error={update.error} />
      <div className="actions">
        <button type="submit" disabled={update.isPending}>
          {update.isPending ? 'Saving…' : 'Save settings'}
        </button>
        <button type="button" className="button-quiet" onClick={reset}>
          Cancel
        </button>
      </div>
    </form>
  )
}

function TransformationNotFound() {
  const { project: projectSlug, transformation: slug } = Route.useParams()

  return (
    <section className="card">
      <h2>Transformation not found</h2>
      <p>
        There is no transformation with the slug <code>{slug}</code> in this project.
      </p>
      <Link to="/p/$project/transformations" params={{ project: projectSlug }}>
        Back to transformations
      </Link>
    </section>
  )
}
