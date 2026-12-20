import { useSuspenseQuery } from '@tanstack/react-query'
import { createFileRoute } from '@tanstack/react-router'
import { useState, type FormEvent } from 'react'
import type { Ingestion, IngestionSource, SourceConnector } from '@/api/client'
import { DisplayNameForm } from '@/components/DisplayNameForm'
import { ErrorMessage } from '@/components/ErrorMessage'
import { Banner } from '@/components/ui/Banner'
import { Button } from '@/components/ui/Button'
import { Card } from '@/components/ui/Card'
import { connectionsQuery, useSourceConnector } from '@/features/connections/api'
import {
  ingestionQuery,
  useRenameIngestion,
  useUpdateIngestion,
} from '@/features/ingestions/api'
import { PythonSourceFields } from '@/features/ingestions/PythonSourceFields'
import {
  type PythonSource,
  pythonSourceProblem,
} from '@/features/ingestions/pythonSource'
import { SourceFields } from '@/features/ingestions/SourceFields'
import { sourceProblem } from '@/features/ingestions/sources'
import { useCanManageProject } from '@/features/projects/api'
import { titleOf, type JsonSchema, type Values } from '@/lib/jsonSchema'

export const Route = createFileRoute('/p/$project/ingestions/$ingestion/settings')({
  loader: ({ context, params }) =>
    context.queryClient.ensureQueryData(connectionsQuery(params.project)),
  component: IngestionSettings,
})

function IngestionSettings() {
  const { project, ingestion: slug } = Route.useParams()
  const { data: ingestion } = useSuspenseQuery(ingestionQuery(project, slug))
  const canManage = useCanManageProject(project)
  const rename = useRenameIngestion(project, slug)

  if (!canManage) {
    return <p className="m-0 text-muted">Only the project owners change an ingestion.</p>
  }

  return (
    <div className="flex max-w-[40rem] flex-col gap-4">
      {ingestion.source.kind === 'python' ? (
        <PythonSourceForm project={project} ingestion={ingestion} saved={ingestion.source} />
      ) : (
        <ConnectorSourceForm project={project} ingestion={ingestion} />
      )}
      <DisplayNameForm displayName={ingestion.display_name} rename={rename} />
    </div>
  )
}

function ConnectorSourceForm({ project, ingestion }: { project: string; ingestion: Ingestion }) {
  const connector = useSourceConnector(ingestion.source.kind)
  return <SourceForm project={project} ingestion={ingestion} connector={connector} />
}

/** Changes the code a Python ingestion runs, and the connection its code gets. A new file
 * runs once an owner publishes it. */
function PythonSourceForm({
  project,
  ingestion,
  saved,
}: {
  project: string
  ingestion: Ingestion
  saved: PythonSource
}) {
  const update = useUpdateIngestion(project, ingestion.slug)
  const { data: connections } = useSuspenseQuery(connectionsQuery(project))
  const [source, setSource] = useState<PythonSource>({
    folder: saved.folder,
    main: saved.main,
    function: saved.function,
  })
  const [connection, setConnection] = useState(ingestion.connection ?? '')
  const problem = pythonSourceProblem(source)

  function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    update.mutate({
      source: { ...source, kind: 'python' },
      connection: connection || null,
    })
  }

  return (
    <Card as="form" onSubmit={onSubmit}>
      <h2>Change its code</h2>
      {update.isSuccess && !update.isPending && (
        <Banner tone="ok" role="status" className="mb-2" onDismiss={() => update.reset()}>
          Settings saved. Publish the folder for runs to run a new file.
        </Banner>
      )}
      <PythonSourceFields
        project={project}
        source={source}
        onChange={setSource}
        connections={connections}
        connection={connection}
        onConnectionChange={setConnection}
      />
      <ErrorMessage error={update.error} />
      <div className="mb-2 flex items-center gap-4">
        <Button type="submit" disabled={update.isPending || problem !== null}>
          {update.isPending ? 'Saving…' : 'Save code'}
        </Button>
        {problem && <span className="text-muted">To save: {problem}.</span>}
      </div>
    </Card>
  )
}

/** Changes what the ingestion copies: its items (tables, resources) and how. */
function SourceForm({
  project,
  ingestion,
  connector,
}: {
  project: string
  ingestion: Ingestion
  connector: SourceConnector
}) {
  const update = useUpdateIngestion(project, ingestion.slug)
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
      {
        onSuccess: (updated) => {
          const next: Values = { ...updated.source }
          delete next.kind
          setSource(next)
          setEditing(false)
        },
      },
    )
  }

  return (
    <Card as="form" onSubmit={onSubmit}>
      <h2>Change what it copies</h2>
      {update.isSuccess && !update.isPending && !editing && (
        <Banner tone="ok" role="status" className="mb-2" onDismiss={() => update.reset()}>
          Settings saved.
        </Banner>
      )}
      {editing ? (
        <>
          <SourceFields
            connector={connector}
            projectSlug={project}
            connection={ingestion.connection ?? ''}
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
