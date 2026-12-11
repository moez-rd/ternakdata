import { useSuspenseQuery } from '@tanstack/react-query'
import { createFileRoute, Link, useNavigate } from '@tanstack/react-router'
import { useState, type FormEvent } from 'react'
import { catalogsQuery } from '@/api/catalogs'
import type { IngestionSource, IngestionTable, RestResource } from '@/api/client'
import { connectionsQuery } from '@/api/connections'
import { useCanManageProject } from '@/api/members'
import { useCreateIngestion } from '@/api/ingestions'
import { Button } from '@/components/ui/Button'
import { Card } from '@/components/ui/Card'
import { ErrorMessage } from '@/components/ErrorMessage'
import { Notice } from '@/components/ui/Notice'
import { PageHeader } from '@/components/PageHeader'
import { ResourceEditor } from '@/components/ResourceEditor'
import { Select } from '@/components/ui/Select'
import { TablePicker } from '@/components/TablePicker'
import { SLUG_PATTERN, slugify } from '@/lib/slug'
import { newResource, resourceProblem } from '@/lib/resources'
import { buttonStyles } from '@/lib/styles'
import { tableProblem } from '@/lib/tables'

export const Route = createFileRoute('/p/$project/ingestions/new')({
  loader: ({ context, params }) =>
    Promise.all([
      context.queryClient.ensureQueryData(connectionsQuery(params.project)),
      context.queryClient.ensureQueryData(catalogsQuery(params.project)),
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

/** A SQL identifier, as the API accepts for schemas and namespaces. */
const IDENTIFIER_PATTERN = '[A-Za-z_][A-Za-z0-9_]*'

function CreateIngestionForm({ projectSlug }: { projectSlug: string }) {
  const navigate = useNavigate()
  const { data: connections } = useSuspenseQuery(connectionsQuery(projectSlug))
  const { data: catalogs } = useSuspenseQuery(catalogsQuery(projectSlug))
  const activeCatalogs = catalogs.filter((catalog) => catalog.status === 'active')
  const createIngestion = useCreateIngestion(projectSlug)
  const [displayName, setDisplayName] = useState('')
  const [editedSlug, setEditedSlug] = useState<string | null>(null)
  const [connection, setConnection] = useState(connections[0]?.slug ?? '')
  const [schemaInput, setSchemaInput] = useState('public')
  // The schema to read tables from: taken from the field when it is left, not per letter.
  const [schema, setSchema] = useState(schemaInput)
  const [catalog, setCatalog] = useState(activeCatalogs[0]?.slug ?? '')
  const [namespace, setNamespace] = useState('')
  const [tables, setTables] = useState<IngestionTable[]>([])
  const [resources, setResources] = useState<RestResource[]>(() => [newResource()])
  const slug = editedSlug ?? slugify(displayName)
  const isRestApi = connections.find((c) => c.slug === connection)?.kind === 'rest_api'
  const source: IngestionSource = isRestApi
    ? { kind: 'rest_api', resources }
    : { kind: 'postgres', db_schema: schema, tables }
  const incomplete = isRestApi
    ? resources.length === 0 || resources.some((r) => resourceProblem(r, resources) !== null)
    : tables.length === 0 || tables.some((table) => tableProblem(table) !== null)

  if (connections.length === 0 || activeCatalogs.length === 0) {
    return (
      <Card>
        <Notice className="mb-0">
          An ingestion needs a{' '}
          <Link to="/p/$project/connections" params={{ project: projectSlug }}>
            connection
          </Link>{' '}
          to read from and an active{' '}
          <Link to="/p/$project/catalogs" params={{ project: projectSlug }}>
            catalog
          </Link>{' '}
          to write to. Create those first.
        </Notice>
      </Card>
    )
  }

  function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    createIngestion.mutate(
      {
        slug,
        display_name: displayName,
        connection,
        source,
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
            setTables([])
            setResources([newResource()])
          }}
          options={connections.map((c) => ({
            value: c.slug,
            label: `${c.display_name} (${c.slug})`,
          }))}
        />
      </label>
      {!isRestApi && (
        <label>
          Schema
          <input
            required
            pattern={IDENTIFIER_PATTERN}
            maxLength={63}
            value={schemaInput}
            onChange={(event) => setSchemaInput(event.target.value)}
            onBlur={() => {
              if (schemaInput !== schema) {
                setSchema(schemaInput)
                setTables([])
              }
            }}
          />
        </label>
      )}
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
      {isRestApi ? (
        <fieldset>
          <legend>Resources</legend>
          <ResourceEditor
            key={connection}
            projectSlug={projectSlug}
            connection={connection}
            value={resources}
            onChange={setResources}
          />
        </fieldset>
      ) : (
        <fieldset>
          <legend>Tables</legend>
          <TablePicker
            projectSlug={projectSlug}
            connection={connection}
            schema={schema}
            value={tables}
            onChange={setTables}
          />
        </fieldset>
      )}
      <ErrorMessage error={createIngestion.error} />
      <div className="mb-2 flex items-center gap-4">
        <Button type="submit" disabled={createIngestion.isPending || incomplete}>
          {createIngestion.isPending ? 'Saving…' : 'Create ingestion'}
        </Button>
        <CancelLink projectSlug={projectSlug} />
      </div>
    </Card>
  )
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
