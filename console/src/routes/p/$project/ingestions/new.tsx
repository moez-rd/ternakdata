import { useSuspenseQuery } from '@tanstack/react-query'
import { createFileRoute, Link, useNavigate } from '@tanstack/react-router'
import { useState, type FormEvent } from 'react'
import { catalogsQuery } from '@/features/catalogs/api'
import type { Connection, Connector, IngestionSource } from '@/api/client'
import { connectionsQuery } from '@/features/connections/api'
import { connectorsQuery } from '@/features/connections/api'
import { useCanManageProject } from '@/features/projects/api'
import { useCreateIngestion } from '@/features/ingestions/api'
import { Button } from '@/components/ui/Button'
import { Card } from '@/components/ui/Card'
import { ErrorMessage } from '@/components/ErrorMessage'
import { Banner } from '@/components/ui/Banner'
import { PageHeader } from '@/components/PageHeader'
import { Select } from '@/components/ui/Select'
import { SourceFields } from '@/features/ingestions/SourceFields'
import { SLUG_PATTERN, slugify } from '@/lib/slug'
import { newSource, sourceProblem } from '@/features/ingestions/sources'
import { buttonStyles } from '@/lib/styles'

export const Route = createFileRoute('/p/$project/ingestions/new')({
  loader: ({ context, params }) =>
    Promise.all([
      context.queryClient.ensureQueryData(connectionsQuery(params.project)),
      context.queryClient.ensureQueryData(catalogsQuery(params.project)),
      context.queryClient.ensureQueryData(connectorsQuery),
    ]),
  component: NewIngestionPage,
})

function NewIngestionPage() {
  const { project: projectSlug } = Route.useParams()
  const canManage = useCanManageProject(projectSlug)

  return (
    <>
      <PageHeader
        back={
          <Link to="/p/$project/ingestions" params={{ project: projectSlug }}>
            Ingestions
          </Link>
        }
        title="New ingestion"
      />
      {canManage ? (
        <CreateIngestionForm projectSlug={projectSlug} />
      ) : (
        <p className="text-muted">Only the project owners create ingestions.</p>
      )}
    </>
  )
}

/** A SQL identifier, as the API accepts for namespaces. */
const IDENTIFIER_PATTERN = '[A-Za-z_][A-Za-z0-9_]*'

function CreateIngestionForm({ projectSlug }: { projectSlug: string }) {
  const navigate = useNavigate()
  const { data: connections } = useSuspenseQuery(connectionsQuery(projectSlug))
  const { data: catalogs } = useSuspenseQuery(catalogsQuery(projectSlug))
  const { data: connectors } = useSuspenseQuery(connectorsQuery)
  const activeCatalogs = catalogs.filter((catalog) => catalog.status === 'active')
  const createIngestion = useCreateIngestion(projectSlug)
  const [displayName, setDisplayName] = useState('')
  const [editedSlug, setEditedSlug] = useState<string | null>(null)
  const [connection, setConnection] = useState(connections[0]?.slug ?? '')
  const connector = connectorOf(connections, connectors, connection)
  const [source, setSource] = useState(() => (connector ? newSource(connector) : {}))
  const [catalog, setCatalog] = useState(activeCatalogs[0]?.slug ?? '')
  const [namespace, setNamespace] = useState('')
  const slug = editedSlug ?? slugify(displayName)

  if (!connector || activeCatalogs.length === 0) {
    return (
      <Card>
        <Banner tone="info" className="mb-0">
          An ingestion needs a{' '}
          <Link to="/p/$project/connections" params={{ project: projectSlug }}>
            connection
          </Link>{' '}
          to read from and an active{' '}
          <Link to="/p/$project/catalogs" params={{ project: projectSlug }}>
            catalog
          </Link>{' '}
          to write to. Create those first.
        </Banner>
      </Card>
    )
  }
  const problem = sourceProblem(connector, source)

  function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    createIngestion.mutate(
      {
        slug,
        display_name: displayName,
        connection,
        source: { ...source, kind: connector?.kind } as IngestionSource,
        catalog,
        namespace,
      },
      {
        onSuccess: (ingestion) =>
          navigate({
            to: '/p/$project/ingestions/$ingestion',
            params: { project: projectSlug, ingestion: ingestion.slug },
          }),
      },
    )
  }

  return (
    <Card as="form" onSubmit={onSubmit}>
      <label>
        Display name
        <input
          required
          maxLength={100}
          value={displayName}
          onChange={(event) => setDisplayName(event.target.value)}
        />
      </label>
      <label>
        Slug
        <input
          required
          pattern={SLUG_PATTERN}
          value={slug}
          onChange={(event) => setEditedSlug(event.target.value)}
        />
        <small className="text-muted">
          3 to 40 lowercase letters, digits or hyphens, starting with a letter. It cannot be changed
          later.
        </small>
      </label>
      <label>
        From connection
        <Select
          value={connection}
          onValueChange={(next) => {
            setConnection(next)
            const nextConnector = connectorOf(connections, connectors, next)
            setSource(nextConnector ? newSource(nextConnector) : {})
          }}
          options={connections.map((c) => ({
            value: c.slug,
            label: `${c.display_name} (${c.slug})`,
          }))}
        />
      </label>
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
        Namespace
        <input
          required
          pattern={IDENTIFIER_PATTERN}
          maxLength={63}
          placeholder={`${connection.replaceAll('-', '_')}_raw`}
          value={namespace}
          onChange={(event) => setNamespace(event.target.value)}
        />
        <small className="text-muted">
          Created on the first run. Tables land as{' '}
          <code>
            {catalog}.{namespace || 'namespace'}.table
          </code>
          .
        </small>
      </label>
      <SourceFields
        key={connection}
        connector={connector}
        projectSlug={projectSlug}
        connection={connection}
        source={source}
        onChange={setSource}
      />
      <ErrorMessage error={createIngestion.error} />
      <div className="mb-2 flex items-center gap-4">
        <Button type="submit" disabled={createIngestion.isPending || problem !== null}>
          {createIngestion.isPending ? 'Saving…' : 'Create ingestion'}
        </Button>
        {problem && <span className="text-muted">To create it: {problem}.</span>}
        <CancelLink projectSlug={projectSlug} />
      </div>
    </Card>
  )
}

/** The connector of the connection `slug`, or undefined when there is none. */
function connectorOf(connections: Connection[], connectors: Connector[], slug: string) {
  const kind = connections.find((c) => c.slug === slug)?.kind
  return connectors.find((c) => c.kind === kind)
}

function CancelLink({ projectSlug }: { projectSlug: string }) {
  return (
    <Link
      to="/p/$project/ingestions"
      params={{ project: projectSlug }}
      className={buttonStyles('quiet')}
    >
      Cancel
    </Link>
  )
}
