import { useSuspenseQuery } from '@tanstack/react-query'
import { createFileRoute, Link, useNavigate } from '@tanstack/react-router'
import { useState, type FormEvent } from 'react'
import { catalogsQuery } from '../../../../api/catalogs'
import type { PipelineTable } from '../../../../api/client'
import { connectionsQuery } from '../../../../api/connections'
import { useCanManageProject } from '../../../../api/members'
import { pipelinesQuery, useCreatePipeline } from '../../../../api/pipelines'
import { ErrorMessage } from '../../../../components/ErrorMessage'
import { TablePicker } from '../../../../components/TablePicker'
import { SLUG_PATTERN, slugify } from '../../../../lib/slug'
import { tableProblem } from '../../../../lib/tables'

export const Route = createFileRoute('/p/$project/pipelines/')({
  loader: ({ context, params }) =>
    Promise.all([
      context.queryClient.ensureQueryData(pipelinesQuery(params.project)),
      // For the new pipeline form.
      context.queryClient.ensureQueryData(connectionsQuery(params.project)),
      context.queryClient.ensureQueryData(catalogsQuery(params.project)),
    ]),
  component: PipelinesPage,
})

function PipelinesPage() {
  const { project: projectSlug } = Route.useParams()
  const { data: pipelines } = useSuspenseQuery(pipelinesQuery(projectSlug))
  const canManage = useCanManageProject(projectSlug)

  return (
    <>
      <p className="muted">
        A pipeline copies tables from a connection's database into a namespace of a catalog.
        Every member can run it; the owners decide what it copies.
      </p>
      {pipelines.length === 0 ? (
        <p className="muted">
          No pipelines yet
          {canManage ? '; create the first one below.' : '. The project owners create them.'}
        </p>
      ) : (
        <table>
          <thead>
            <tr>
              <th>Name</th>
              <th>From</th>
              <th>Into</th>
              <th>Tables</th>
            </tr>
          </thead>
          <tbody>
            {pipelines.map((pipeline) => (
              <tr key={pipeline.id}>
                <td>
                  <Link
                    to="/p/$project/pipelines/$pipeline"
                    params={{ project: projectSlug, pipeline: pipeline.slug }}
                  >
                    {pipeline.display_name}
                  </Link>
                </td>
                <td>
                  <code>
                    {pipeline.connection}.{pipeline.source_schema}
                  </code>
                </td>
                <td>
                  <code>
                    {pipeline.catalog}.{pipeline.namespace}
                  </code>
                </td>
                <td>{pipeline.tables.map((table) => table.name).join(', ')}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {canManage && <CreatePipelineForm projectSlug={projectSlug} />}
    </>
  )
}

/** A SQL identifier, as the API accepts for schemas and namespaces. */
const IDENTIFIER_PATTERN = '[A-Za-z_][A-Za-z0-9_]*'

function CreatePipelineForm({ projectSlug }: { projectSlug: string }) {
  const navigate = useNavigate()
  const { data: connections } = useSuspenseQuery(connectionsQuery(projectSlug))
  const { data: catalogs } = useSuspenseQuery(catalogsQuery(projectSlug))
  const activeCatalogs = catalogs.filter((catalog) => catalog.status === 'active')
  const createPipeline = useCreatePipeline(projectSlug)
  const [displayName, setDisplayName] = useState('')
  const [editedSlug, setEditedSlug] = useState<string | null>(null)
  const [connection, setConnection] = useState(connections[0]?.slug ?? '')
  const [schemaInput, setSchemaInput] = useState('public')
  // The schema to read tables from: taken from the field when it is left, not per letter.
  const [schema, setSchema] = useState(schemaInput)
  const [catalog, setCatalog] = useState(activeCatalogs[0]?.slug ?? '')
  const [namespace, setNamespace] = useState('')
  const [tables, setTables] = useState<PipelineTable[]>([])
  const slug = editedSlug ?? slugify(displayName)
  const problems = tables.some((table) => tableProblem(table) !== null)

  if (connections.length === 0 || activeCatalogs.length === 0) {
    return (
      <section className="card">
        <h2>New pipeline</h2>
        <p className="notice">
          A pipeline needs a{' '}
          <Link to="/p/$project/connections" params={{ project: projectSlug }}>
            connection
          </Link>{' '}
          to read from and an active{' '}
          <Link to="/p/$project/catalogs" params={{ project: projectSlug }}>
            catalog
          </Link>{' '}
          to write to. Create those first.
        </p>
      </section>
    )
  }

  function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    createPipeline.mutate(
      {
        slug,
        display_name: displayName,
        connection,
        source_schema: schema,
        catalog,
        namespace,
        tables,
      },
      {
        onSuccess: (pipeline) =>
          navigate({
            to: '/p/$project/pipelines/$pipeline',
            params: { project: projectSlug, pipeline: pipeline.slug },
          }),
      },
    )
  }

  return (
    <form className="card" onSubmit={onSubmit}>
      <h2>New pipeline</h2>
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
        <small className="muted">
          3 to 40 lowercase letters, digits or hyphens, starting with a letter. It cannot be
          changed later.
        </small>
      </label>
      <label>
        From connection
        <select
          value={connection}
          onChange={(event) => {
            setConnection(event.target.value)
            setTables([])
          }}
        >
          {connections.map((c) => (
            <option key={c.slug} value={c.slug}>
              {c.display_name} ({c.slug})
            </option>
          ))}
        </select>
      </label>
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
        Namespace
        <input
          required
          pattern={IDENTIFIER_PATTERN}
          maxLength={63}
          placeholder={`${connection.replaceAll('-', '_')}_raw`}
          value={namespace}
          onChange={(event) => setNamespace(event.target.value)}
        />
        <small className="muted">
          Created on the first run. Tables land as{' '}
          <code>
            {catalog}.{namespace || 'namespace'}.table
          </code>
          .
        </small>
      </label>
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
      <ErrorMessage error={createPipeline.error} />
      <button
        type="submit"
        disabled={createPipeline.isPending || tables.length === 0 || problems}
      >
        {createPipeline.isPending ? 'Saving…' : 'Create pipeline'}
      </button>
    </form>
  )
}
