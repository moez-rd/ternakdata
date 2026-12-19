import { useQuery, useSuspenseQuery } from '@tanstack/react-query'
import { createFileRoute, Link, useNavigate } from '@tanstack/react-router'
import { useState, type FormEvent } from 'react'
import type { Connection, Connector, IngestionSource } from '@/api/client'
import { FormPage, FormSection } from '@/components/templates/FormPage'
import { TemplateHeader } from '@/components/templates/TemplateHeader'
import { Banner } from '@/components/ui/Banner'
import type { BreadcrumbItem } from '@/components/ui/Breadcrumb'
import { Select } from '@/components/ui/Select'
import { catalogsQuery, volumesQuery } from '@/features/catalogs/api'
import { connectionsQuery, connectorsQuery } from '@/features/connections/api'
import { useCreateIngestion } from '@/features/ingestions/api'
import { SourceFields } from '@/features/ingestions/SourceFields'
import { newSource, sourceProblem } from '@/features/ingestions/sources'
import { useCanManageProject } from '@/features/projects/api'
import { SLUG_PATTERN, slugify } from '@/lib/slug'

export const Route = createFileRoute('/p/$project/ingestions/new')({
  staticData: { template: true },
  loader: ({ context, params }) =>
    Promise.all([
      context.queryClient.ensureQueryData(connectionsQuery(params.project)),
      context.queryClient.ensureQueryData(catalogsQuery(params.project)),
      context.queryClient.ensureQueryData(connectorsQuery),
    ]),
  component: NewIngestionPage,
})

function NewIngestionPage() {
  const { project } = Route.useParams()
  const canManage = useCanManageProject(project)
  const breadcrumb: BreadcrumbItem[] = [
    { label: project, to: '/p/$project', params: { project } },
    { label: 'Ingestions', to: '/p/$project/ingestions', params: { project } },
    { label: 'Create' },
  ]

  if (!canManage) {
    return (
      <div className="flex max-w-[640px] flex-col gap-5 px-8 pt-6 pb-12 max-md:px-4">
        <TemplateHeader breadcrumb={breadcrumb} title="Create ingestion" />
        <p className="m-0 text-muted">Only the project owners create ingestions.</p>
      </div>
    )
  }

  return <CreateIngestionForm project={project} breadcrumb={breadcrumb} />
}

/** A SQL identifier, as the API accepts for namespaces. */
const IDENTIFIER_PATTERN = '[A-Za-z_][A-Za-z0-9_]*'

function CreateIngestionForm({
  project,
  breadcrumb,
}: {
  project: string
  breadcrumb: BreadcrumbItem[]
}) {
  const navigate = useNavigate()
  const { data: connections } = useSuspenseQuery(connectionsQuery(project))
  const { data: catalogs } = useSuspenseQuery(catalogsQuery(project))
  const { data: connectors } = useSuspenseQuery(connectorsQuery)
  const activeCatalogs = catalogs.filter((catalog) => catalog.status === 'active')
  const createIngestion = useCreateIngestion(project)
  const [displayName, setDisplayName] = useState('')
  const [editedSlug, setEditedSlug] = useState<string | null>(null)
  const [connection, setConnection] = useState(connections[0]?.slug ?? '')
  const connector = connectorOf(connections, connectors, connection)
  const [source, setSource] = useState(() => (connector ? newSource(connector) : {}))
  const [catalog, setCatalog] = useState(activeCatalogs[0]?.slug ?? '')
  const [namespace, setNamespace] = useState('')
  // For files: the volume, as namespace.name, and the folder in it.
  const files = connector?.reads === 'files'
  const volumes = useQuery({ ...volumesQuery(project, catalog), enabled: files && !!catalog })
  const [chosenVolume, setChosenVolume] = useState('')
  const [folder, setFolder] = useState('')
  const volumeKeys = (volumes.data ?? []).map((v) => `${v.namespace}.${v.name}`)
  const volume = volumeKeys.includes(chosenVolume) ? chosenVolume : (volumeKeys[0] ?? '')
  const slug = editedSlug ?? slugify(displayName)

  if (!connector || activeCatalogs.length === 0) {
    return (
      <div className="flex max-w-[640px] flex-col gap-5 px-8 pt-6 pb-12 max-md:px-4">
        <TemplateHeader breadcrumb={breadcrumb} title="Create ingestion" />
        <Banner tone="info" className="mb-0">
          An ingestion needs a{' '}
          <Link to="/p/$project/connections" params={{ project }}>
            connection
          </Link>{' '}
          to read from and an active{' '}
          <Link to="/p/$project/catalog" params={{ project }}>
            catalog
          </Link>{' '}
          to write to. Create those first.
        </Banner>
      </div>
    )
  }
  const problem =
    files && !volume
      ? volumes.isPending
        ? 'wait for the volumes to load'
        : `create a volume in catalog ${catalog} first`
      : sourceProblem(connector, source)

  function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    createIngestion.mutate(
      {
        slug,
        display_name: displayName,
        connection,
        source: { ...source, kind: connector?.kind } as IngestionSource,
        catalog,
        namespace: files ? volume.split('.')[0] : namespace,
        volume: files ? volume.split('.')[1] : null,
        folder: files ? folder : '',
      },
      {
        onSuccess: (ingestion) =>
          navigate({
            to: '/p/$project/ingestions/$ingestion',
            params: { project, ingestion: ingestion.slug },
            search: { created: true },
          }),
      },
    )
  }

  return (
    <FormPage
      breadcrumb={breadcrumb}
      title="Create ingestion"
      submitLabel={createIngestion.isPending ? 'Creating…' : 'Create ingestion'}
      pending={createIngestion.isPending || problem !== null}
      extraActions={
        problem && <span className="self-center text-sm text-muted">To create it: {problem}.</span>
      }
      error={createIngestion.error}
      cancel={{ to: '/p/$project/ingestions', params: { project } }}
      onSubmit={onSubmit}
    >
      <FormSection title="General">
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
            3 to 40 lowercase letters, digits or hyphens, starting with a letter. It cannot be
            changed later.
          </small>
        </label>
      </FormSection>
      <FormSection title="Target">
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
        {files ? (
          <VolumeFields
            project={project}
            catalog={catalog}
            keys={volumeKeys}
            loading={volumes.isPending}
            volume={volume}
            onVolumeChange={setChosenVolume}
            folder={folder}
            onFolderChange={setFolder}
          />
        ) : (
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
        )}
      </FormSection>
      <FormSection title="Source">
        <SourceFields
          key={connection}
          connector={connector}
          projectSlug={project}
          connection={connection}
          source={source}
          onChange={setSource}
        />
      </FormSection>
    </FormPage>
  )
}

/** Where files go: a volume of the catalog, and a folder in it. */
function VolumeFields({
  project,
  catalog,
  keys,
  loading,
  volume,
  onVolumeChange,
  folder,
  onFolderChange,
}: {
  project: string
  catalog: string
  keys: string[]
  loading: boolean
  volume: string
  onVolumeChange: (key: string) => void
  folder: string
  onFolderChange: (folder: string) => void
}) {
  const [namespace, name] = volume.split('.')
  const shown = folder.replace(/^\/+|\/+$/g, '')
  return (
    <>
      <label>
        Volume
        {keys.length > 0 ? (
          <Select
            value={volume}
            onValueChange={onVolumeChange}
            options={keys.map((key) => ({ value: key, label: key }))}
          />
        ) : (
          <small className="text-muted">
            {loading ? (
              'Loading the volumes…'
            ) : (
              <>
                Catalog {catalog} has no volume. Create one in the{' '}
                <Link to="/p/$project/catalog" params={{ project }}>
                  catalog explorer
                </Link>{' '}
                first.
              </>
            )}
          </small>
        )}
      </label>
      <label>
        Folder
        <input
          maxLength={900}
          placeholder="Optional, such as landing/shop"
          value={folder}
          onChange={(event) => onFolderChange(event.target.value)}
        />
        <small className="text-muted">
          Each set of files goes in a folder of its name below it, keeping its paths:{' '}
          <code className="wrap-anywhere">
            volume://{catalog}/{namespace || 'namespace'}/{name || 'volume'}/
            {shown ? `${shown}/` : ''}set/path
          </code>
          . Each run copies the files new or changed since the last.
        </small>
      </label>
    </>
  )
}

/** The connector of the connection `slug`, or undefined when there is none. */
function connectorOf(connections: Connection[], connectors: Connector[], slug: string) {
  const kind = connections.find((c) => c.slug === slug)?.kind
  return connectors.find((c) => c.kind === kind)
}
