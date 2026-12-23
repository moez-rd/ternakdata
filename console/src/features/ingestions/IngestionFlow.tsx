import { useQuery } from '@tanstack/react-query'
import { Link } from '@tanstack/react-router'
import type { Ingestion } from '@/api/client'
import { ConnectorIcon } from '@/components/ConnectorIcon'
import { Icon } from '@/components/Icon'
import { Flow, FlowNode } from '@/components/ui/Flow'
import { Properties, Property } from '@/components/ui/Properties'
import { catalogQuery } from '@/features/catalogs/api'
import { catalogLink, namespaceLink, volumeLink } from '@/features/catalogs/paths'
import { useSourceConnector } from '@/features/connections/api'
import { pythonMainPath, type PythonSource } from '@/features/ingestions/pythonSource'
import { sourceVolume } from '@/features/ingestions/targetText'
import { useWorkspaceName } from '@/features/workspaces/api'
import { workspaceFileLink } from '@/features/workspaces/workspacePaths'
import { schemaPairs, type JsonSchema, type Values } from '@/lib/jsonSchema'

/** What an ingestion reads and where it writes. */
export function IngestionFlow({
  project,
  ingestion,
  over,
}: {
  project: string
  ingestion: Ingestion
  /** What passes: "4 tables". */
  over?: string
}) {
  const { source } = ingestion
  return (
    <Flow
      over={over}
      from={
        <FlowNode title="Source" icon={<ConnectorIcon kind={source.kind} />}>
          <Properties columns={3}>
            {source.kind === 'python' ? (
              <PythonSource project={project} ingestion={ingestion} source={source} />
            ) : (
              <ConnectorSource project={project} ingestion={ingestion} />
            )}
          </Properties>
        </FlowNode>
      }
      to={
        <FlowNode
          title="Destination"
          icon={
            <Icon
              name={ingestion.volume ? 'volume' : 'database'}
              size={32}
              className="text-accent"
            />
          }
        >
          <Destination project={project} ingestion={ingestion} />
        </FlowNode>
      }
    />
  )
}

function ConnectionLink({ project, ingestion }: { project: string; ingestion: Ingestion }) {
  const { connection } = ingestion
  return (
    connection && (
      <Property label="Connection">
        <Link
          to="/p/$project/connections/$connection"
          params={{ project, connection: connection.id }}
        >
          {connection.display_name}
        </Link>
      </Property>
    )
  )
}

function ConnectorSource({ project, ingestion }: { project: string; ingestion: Ingestion }) {
  const connector = useSourceConnector(ingestion.source.kind)
  const volume = sourceVolume(ingestion)
  return (
    <>
      <ConnectionLink project={project} ingestion={ingestion} />
      {volume ? (
        <Property label="Volume">
          <Link {...volumeLink(project, volume.catalog, volume.namespace, volume.volume)}>
            {volume.catalog}.{volume.namespace}.{volume.volume}
          </Link>
        </Property>
      ) : (
        <Property label="Type">{connector.title}</Property>
      )}
      {schemaPairs(connector.source_schema as JsonSchema, ingestion.source as Values, [
        connector.source_items,
        'kind',
        'volume',
      ]).map(({ label, text }) => (
        <Property key={label} label={label}>
          {text}
        </Property>
      ))}
    </>
  )
}

function PythonSource({
  project,
  ingestion,
  source,
}: {
  project: string
  ingestion: Ingestion
  source: PythonSource
}) {
  const path = pythonMainPath(source)
  const workspace = useWorkspaceName({ project, id: source.workspace_id })
  return (
    <>
      <Property label="Workspace">{workspace}</Property>
      <Property label="Code">
        <Link {...workspaceFileLink(project, source.workspace_id, path)}>{path}</Link>
      </Property>
      <Property label="Function">{source.function}</Property>
      <ConnectionLink project={project} ingestion={ingestion} />
    </>
  )
}

function Destination({ project, ingestion }: { project: string; ingestion: Ingestion }) {
  const { catalog: name, namespace, volume, folder } = ingestion
  // Not found when the caller may read nothing in it: then its page would not open either.
  const { data: catalog, isError: closed } = useQuery(catalogQuery(project, name))
  return (
    <Properties columns={3}>
      <Property label="Catalog">
        {closed ? name : <Link {...catalogLink(project, name)}>{catalog?.display_name ?? name}</Link>}
      </Property>
      <Property label="Namespace">
        {closed ? namespace : <Link {...namespaceLink(project, name, [namespace])}>{namespace}</Link>}
      </Property>
      {volume && (
        <Property label="Volume" note={folder && `Folder ${folder}`}>
          {closed ? (
            volume
          ) : (
            <Link
              {...volumeLink(project, name, namespace, volume)}
              search={folder ? { path: folder } : {}}
            >
              {volume}
            </Link>
          )}
        </Property>
      )}
    </Properties>
  )
}
