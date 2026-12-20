import { useQueries, useQuery, useSuspenseQuery } from '@tanstack/react-query'
import { createFileRoute, Link, useNavigate } from '@tanstack/react-router'
import { useState, type FormEvent } from 'react'
import type { Connection, Connector, IngestionSource } from '@/api/client'
import { FormPage, FormSection } from '@/components/templates/FormPage'
import { TemplateHeader } from '@/components/templates/TemplateHeader'
import { Banner } from '@/components/ui/Banner'
import type { BreadcrumbItem } from '@/components/ui/Breadcrumb'
import { Select } from '@/components/ui/Select'
import { catalogsQuery, volumesQuery } from '@/features/catalogs/api'
import {
  connectionsQuery,
  connectorsQuery,
  PYTHON_SOURCE,
  readsSource,
  VOLUME_SOURCE,
  volumeConnector,
  volumeSourceQuery,
} from '@/features/connections/api'
import { useCreateIngestion } from '@/features/ingestions/api'
import { PythonSourceFields } from '@/features/ingestions/PythonSourceFields'
import {
  newPythonSource,
  pythonSourceProblem,
} from '@/features/ingestions/pythonSource'
import { SourceFields } from '@/features/ingestions/SourceFields'
import { newSource, sourceProblem } from '@/features/ingestions/sources'
import { useCanManageProject } from '@/features/projects/api'
import { workspacesQuery } from '@/features/workspaces/api'
import { SLUG_PATTERN, slugify } from '@/lib/slug'

/** From the catalog explorer's Load into table: the volume, as catalog.namespace.volume, and
 * a folder in it, to read. */
type NewIngestionSearch = { volume?: string; path?: string }

export const Route = createFileRoute('/p/$project/ingestions/new')({
  staticData: { template: true },
  validateSearch: (search: Record<string, unknown>): NewIngestionSearch => ({
    volume: typeof search.volume === 'string' ? search.volume : undefined,
    path: typeof search.path === 'string' ? search.path : undefined,
  }),
  loader: ({ context, params }) =>
    Promise.all([
      context.queryClient.ensureQueryData(connectionsQuery(params.project)),
      context.queryClient.ensureQueryData(workspacesQuery(params.project)),
      context.queryClient.ensureQueryData(catalogsQuery(params.project)),
      context.queryClient.ensureQueryData(connectorsQuery),
      context.queryClient.ensureQueryData(volumeSourceQuery),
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
/** "From" for the volume source and for Python code: no connection slug starts with a colon. */
const FROM_VOLUME = ':volume'
const FROM_PYTHON = ':python'

function CreateIngestionForm({
  project,
  breadcrumb,
}: {
  project: string
  breadcrumb: BreadcrumbItem[]
}) {
  const navigate = useNavigate()
  const search = Route.useSearch()
  const { data: connections } = useSuspenseQuery(connectionsQuery(project))
  const { data: catalogs } = useSuspenseQuery(catalogsQuery(project))
  const { data: connectors } = useSuspenseQuery(connectorsQuery)
  const { data: volumeSource } = useSuspenseQuery(volumeSourceQuery)
  const activeCatalogs = catalogs.filter((catalog) => catalog.status === 'active')
  // Connections an ingestion reads through its connector; any connection serves Python code.
  const readable = connections.filter((c) => {
    const connector = connectors.find((k) => k.kind === c.kind)
    return connector !== undefined && readsSource(connector)
  })
  const createIngestion = useCreateIngestion(project)
  const [displayName, setDisplayName] = useState('')
  const [editedSlug, setEditedSlug] = useState<string | null>(null)
  // A connection's slug, FROM_VOLUME to read files of a volume, or FROM_PYTHON for code.
  const [from, setFrom] = useState(
    search.volume || readable.length === 0 ? FROM_VOLUME : readable[0].slug,
  )
  const readsVolume = from === FROM_VOLUME
  const python = from === FROM_PYTHON
  const connector = readsVolume
    ? volumeConnector(volumeSource)
    : connectorOf(readable, connectors, from)
  const [pythonSource, setPythonSource] = useState(newPythonSource)
  // The connection Python code gets, or empty for none.
  const [codeConnection, setCodeConnection] = useState('')
  const [source, setSource] = useState(() =>
    search.volume
      ? { tables: [loadedFolder(search.volume, search.path ?? '')] }
      : connector
        ? newSource(connector)
        : {},
  )
  // For a volume source: every volume of the active catalogs, as catalog.namespace.volume.
  const readableVolumes = useQueries({
    queries: activeCatalogs.map((c) => ({ ...volumesQuery(project, c.slug), enabled: readsVolume })),
  })
  const readableKeys = readableVolumes.flatMap((query) =>
    (query.data ?? []).map((v) => `${v.catalog}.${v.namespace}.${v.name}`),
  )
  const [chosenSourceVolume, setChosenSourceVolume] = useState(search.volume ?? '')
  const sourceVolume = readableKeys.includes(chosenSourceVolume)
    ? chosenSourceVolume
    : (readableKeys[0] ?? '')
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

  if ((!connector && !python) || activeCatalogs.length === 0) {
    return (
      <div className="flex max-w-[640px] flex-col gap-5 px-8 pt-6 pb-12 max-md:px-4">
        <TemplateHeader breadcrumb={breadcrumb} title="Create ingestion" />
        <Banner tone="info" className="mb-0">
          An ingestion reads a{' '}
          <Link to="/p/$project/connections" params={{ project }}>
            connection
          </Link>{' '}
          , files of a volume or Python code, and writes to an active{' '}
          <Link to="/p/$project/catalog" params={{ project }}>
            catalog
          </Link>
          . Create one first.
        </Banner>
      </div>
    )
  }
  const problem = python
    ? pythonSourceProblem(pythonSource)
    : readsVolume && !sourceVolume
      ? readableVolumes.some((query) => query.isPending)
        ? 'wait for the volumes to load'
        : 'create a volume to read first'
      : files && !volume
        ? volumes.isPending
          ? 'wait for the volumes to load'
          : `create a volume in catalog ${catalog} first`
        : connector
          ? sourceProblem(connector, source)
          : null

  function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    createIngestion.mutate(
      {
        slug,
        display_name: displayName,
        connection: python ? codeConnection || null : readsVolume ? null : from,
        source: (python
          ? { ...pythonSource, kind: PYTHON_SOURCE }
          : readsVolume
            ? { ...source, kind: VOLUME_SOURCE, volume: sourceVolume }
            : { ...source, kind: connector?.kind }) as IngestionSource,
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
          From
          <Select
            value={from}
            onValueChange={(next) => {
              setFrom(next)
              const nextConnector =
                next === FROM_VOLUME
                  ? volumeConnector(volumeSource)
                  : connectorOf(readable, connectors, next)
              setSource(nextConnector ? newSource(nextConnector) : {})
            }}
            options={[
              ...readable.map((c) => ({
                value: c.slug,
                label: `${c.display_name} (${c.slug})`,
              })),
              { value: FROM_VOLUME, label: 'Files of a volume' },
              { value: FROM_PYTHON, label: 'Python code from the workspace' },
            ]}
          />
        </label>
        {readsVolume && (
          <SourceVolumeField
            project={project}
            keys={readableKeys}
            loading={readableVolumes.some((query) => query.isPending)}
            volume={sourceVolume}
            onChange={setChosenSourceVolume}
          />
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
              placeholder={`${(python ? pythonSource.function : readsVolume ? sourceVolume.split('.')[2] || 'files' : from).replaceAll('-', '_')}_raw`}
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
        {python || !connector ? (
          <PythonSourceFields
            project={project}
            source={pythonSource}
            onChange={setPythonSource}
            connections={connections}
            connection={codeConnection}
            onConnectionChange={setCodeConnection}
          />
        ) : (
          <SourceFields
            key={from}
            connector={connector}
            projectSlug={project}
            connection={readsVolume ? '' : from}
            source={source}
            onChange={setSource}
          />
        )}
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

/** The volume a volume source reads, of any active catalog. */
function SourceVolumeField({
  project,
  keys,
  loading,
  volume,
  onChange,
}: {
  project: string
  keys: string[]
  loading: boolean
  volume: string
  onChange: (key: string) => void
}) {
  return (
    <label>
      Volume
      {keys.length > 0 ? (
        <Select
          value={volume}
          onValueChange={onChange}
          options={keys.map((key) => ({ value: key, label: key }))}
        />
      ) : (
        <small className="text-muted">
          {loading ? (
            'Loading the volumes…'
          ) : (
            <>
              No catalog has a volume. Create one in the{' '}
              <Link to="/p/$project/catalog" params={{ project }}>
                catalog explorer
              </Link>{' '}
              first.
            </>
          )}
        </small>
      )}
      <small className="text-muted">
        Its CSV, JSON or Parquet files load into tables. Each run reads the files new or changed
        since the last, and every row gets <code>_file_path</code> and{' '}
        <code>_file_modified_at</code>.
      </small>
    </label>
  )
}

/** A set of files to load, for a folder of a volume: into a table named after the folder. */
function loadedFolder(volume: string, folder: string) {
  const path = folder.replace(/^\/+|\/+$/g, '')
  const last = path.split('/').pop() || volume.split('.').pop() || 'files'
  let name = last.toLowerCase().replace(/[^a-z0-9_]+/g, '_').slice(0, 63)
  if (!/^[a-z_]/.test(name)) {
    name = `_${name}`.slice(0, 63)
  }
  return { name, path, glob: '**', format: 'csv', mode: 'append', primary_key: [] }
}

/** The connector that reads the connection `slug`, or undefined when there is none. */
function connectorOf(connections: Connection[], connectors: Connector[], slug: string) {
  const kind = connections.find((c) => c.slug === slug)?.kind
  const connector = connectors.find((c) => c.kind === kind)
  return connector && readsSource(connector) ? connector : undefined
}
