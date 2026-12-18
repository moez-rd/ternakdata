import { useQuery, useSuspenseQuery } from '@tanstack/react-query'
import { createFileRoute, Link, notFound, useNavigate } from '@tanstack/react-router'
import { useState, type FormEvent } from 'react'
import { catalogsQuery } from '@/features/catalogs/api'
import { ApiError, type Run, type Transformation } from '@/api/client'
import { useCanManageProject } from '@/features/projects/api'
import { isQueued } from '@/features/runs/api'
import {
  codeSourcesQuery,
  transformationKindsQuery,
  useCodeSource,
  useTransformationKind,
} from '@/features/transformations/api'
import {
  transformationQuery,
  transformationRunsQuery,
  useDeleteTransformation,
  useRenameTransformation,
  useCancelTransformationRun,
  useStartTransformationRun,
  useUpdateTransformation,
} from '@/features/transformations/api'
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
import { Banner } from '@/components/ui/Banner'
import {
  CodeFields,
  KindFields,
  TransformationDetails,
} from '@/features/transformations/TransformationFields'
import { Select } from '@/components/ui/Select'
import { RunLog } from '@/features/runs/RunLog'
import { RunOrigin } from '@/features/runs/RunOrigin'
import { RunStatusCell } from '@/features/runs/RunStatusCell'
import { StatusBadge } from '@/components/StatusBadge'
import { formatDateTime, formatDuration } from '@/lib/format'
import type { Values } from '@/lib/jsonSchema'
import { nodeSummary, transformationResult } from '@/features/runs/runs'

export const Route = createFileRoute('/p/$project/transformations/$transformation')({
  loader: async ({ context, params }) => {
    try {
      await Promise.all([
        context.queryClient.ensureQueryData(
          transformationQuery(params.project, params.transformation),
        ),
        context.queryClient.ensureQueryData(transformationKindsQuery),
        context.queryClient.ensureQueryData(codeSourcesQuery),
      ])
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
  const kind = useTransformationKind(transformation.kind)
  const source = useCodeSource(transformation.code.kind)

  return (
    <>
      <Card>
        <h2>{transformation.display_name}</h2>
        <Details>
          <dt>Kind</dt>
          <dd>{kind.title}</dd>
          <dt>Code</dt>
          <dd>
            {source.title}
            {transformation.has_code_secret && (
              <span className="text-muted"> (with a {source.secret.label.toLowerCase()})</span>
            )}
          </dd>
          <TransformationDetails
            source={source}
            kind={kind}
            code={transformation.code}
            settings={transformation.settings}
          />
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
        </Details>
      </Card>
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
  const cancel = useCancelTransformationRun(projectSlug, slug)
  // One run may wait while another runs: no more until it has started.
  const waiting = runs.data?.some(isQueued) ?? false
  // The run whose nodes are shown: the one picked, or else the latest.
  const [picked, setPicked] = useState<string | null>(null)
  const shown = runs.data?.find((run) => run.id === picked) ?? runs.data?.[0]
  const [confirming, setConfirming] = useState(false)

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
          onClick={() => setConfirming(true)}
        >
          <Icon name="refresh" />
          Full refresh…
        </Button>
        <ErrorMessage error={start.error} />
        <ErrorMessage error={cancel.error} />
      </div>
      <NoOrchestrator when={waiting} />
      <FullRefreshNotice
        open={confirming}
        disabled={start.isPending || waiting}
        onStart={() =>
          start.mutate(
            { command: 'build', select: [], exclude: [], full_refresh: true },
            {
              onSuccess: () => {
                setConfirming(false)
                setPicked(null)
              },
            },
          )
        }
        onCancel={() => setConfirming(false)}
      >
        <p>
          A full refresh runs <code>dbt build --full-refresh</code>: incremental models
          are built again from scratch, from all the data they read, instead of adding to
          what they hold. It takes longer than a usual run.
        </p>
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
                <th>Commit</th>
                <th>Nodes</th>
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
                    {transformationResult(run)?.commit ? (
                      <code>{transformationResult(run)?.commit?.slice(0, 7)}</code>
                    ) : (
                      '—'
                    )}
                  </td>
                  <td>
                    {nodeSummary(run)}
                    {run.error && <span className="text-danger">{run.error}</span>}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        ))}
      {shown && <NodesTable run={shown} />}
      {shown && <RunLog project={projectSlug} run={shown} />}
    </Card>
  )
}

function NodesTable({ run }: { run: Run }) {
  const result = transformationResult(run)
  if (!result || result.nodes.length === 0) {
    return null
  }
  return (
    <>
      <h3 className="wrap-anywhere">
        Nodes of the run of {formatDateTime(run.started_at ?? run.created_at)}
        {result.commit && (
          <>
            , commit <code>{result.commit}</code>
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
          {result.nodes.map((node) => (
            <tr key={`${node.kind}.${node.name}`}>
              <td className="wrap-anywhere">
                {node.name}
                {node.message && <span className="text-danger">{node.message}</span>}
              </td>
              <td>{node.kind}</td>
              <td>
                <StatusBadge status={node.status} />
              </td>
              <td className="whitespace-nowrap">{node.seconds.toFixed(1)} s</td>
              <td className="wrap-anywhere">{node.relation ? <code>{node.relation}</code> : '—'}</td>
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
  const kind = useTransformationKind(transformation.kind)
  const source = useCodeSource(transformation.code.kind)
  const { data: catalogs } = useQuery(catalogsQuery(projectSlug))
  const activeCatalogs = (catalogs ?? []).filter((catalog) => catalog.status === 'active')
  const [code, setCode] = useState<Values>(transformation.code)
  const [settings, setSettings] = useState<Values>(transformation.settings)
  const [secret, setSecret] = useState('')
  const [removeSecret, setRemoveSecret] = useState(false)
  const [catalog, setCatalog] = useState(transformation.catalog)
  const [namespace, setNamespace] = useState(transformation.namespace)
  const [editing, setEditing] = useState(false)
  // As the control plane decides for Git: a token is kept for the same repository only.
  const newPlace = code.url !== transformation.code.url
  const secretLabel = source.secret.label.toLowerCase()

  function reset() {
    setCode(transformation.code)
    setSettings(transformation.settings)
    setSecret('')
    setRemoveSecret(false)
    setCatalog(transformation.catalog)
    setNamespace(transformation.namespace)
    setEditing(false)
  }

  function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    update.mutate(
      {
        code: code as Transformation['code'],
        settings,
        // Empty removes the saved secret; null keeps it.
        code_secret: removeSecret ? '' : secret || null,
        catalog,
        namespace,
      },
      { onSuccess: () => setEditing(false) },
    )
  }

  if (!editing) {
    return (
      <Card>
        <h2>Settings</h2>
        <p className="text-muted">
          Change where the code is, its {secretLabel}, the {kind.title} settings or where
          models are written. Tables and views already built stay where they are.
        </p>
        <Button type="button" onClick={() => setEditing(true)}>
          Change settings
        </Button>
      </Card>
    )
  }

  return (
    <Card as="form" onSubmit={onSubmit}>
      <h2>Settings</h2>
      <CodeFields
        source={source}
        code={code}
        onChange={setCode}
        secret={secret}
        onSecretChange={setSecret}
        savedSecret={transformation.has_code_secret && !newPlace && !removeSecret}
      />
      {transformation.has_code_secret &&
        (newPlace ? (
          <Banner tone="warn">
            The saved {secretLabel} is removed with a new repository URL: enter one for the
            new repository if it needs it.
          </Banner>
        ) : (
          <Checkbox checked={removeSecret} onCheckedChange={setRemoveSecret}>
            Remove the saved {secretLabel}
          </Checkbox>
        ))}
      <KindFields kind={kind} settings={settings} onChange={setSettings} />
      <label>
        Into catalog
        <Select
          value={catalog}
          onValueChange={setCatalog}
          options={activeCatalogs.map((c) => ({
            value: c.slug,
            label: `${c.display_name} (${c.slug})`,
          }))}
        />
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
      <div className="mb-2 flex items-center gap-4">
        <Button type="submit" disabled={update.isPending}>
          {update.isPending ? 'Saving…' : 'Save settings'}
        </Button>
        <Button type="button" variant="quiet" onClick={reset}>
          Cancel
        </Button>
      </div>
    </Card>
  )
}

function TransformationNotFound() {
  const { project: projectSlug, transformation: slug } = Route.useParams()

  return (
    <Card>
      <h2>Transformation not found</h2>
      <p>
        There is no transformation with the slug <code>{slug}</code> in this project.
      </p>
      <Link to="/p/$project/transformations" params={{ project: projectSlug }}>
        Back to transformations
      </Link>
    </Card>
  )
}
