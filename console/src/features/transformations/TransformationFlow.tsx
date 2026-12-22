import { useQuery } from '@tanstack/react-query'
import { Link } from '@tanstack/react-router'
import type { Transformation } from '@/api/client'
import { Icon, type IconName } from '@/components/Icon'
import { Flow, FlowNode } from '@/components/ui/Flow'
import { Properties, Property } from '@/components/ui/Properties'
import { catalogQuery } from '@/features/catalogs/api'
import { catalogLink, namespaceLink } from '@/features/catalogs/paths'
import { useCodeSource, useTransformationKind } from '@/features/transformations/api'
import { mainFilePath } from '@/features/versions/publishedTarget'
import { useWorkspaceName } from '@/features/workspaces/api'
import { workspaceFileLink } from '@/features/workspaces/workspacePaths'
import { schemaPairs, type JsonSchema, type Values } from '@/lib/jsonSchema'

const KIND_ICONS: Record<string, IconName> = {
  dbt: 'transformations',
  python: 'file-py',
  notebook: 'notebook',
}

/** The code a transformation runs and where it writes. */
export function TransformationFlow({
  project,
  transformation,
}: {
  project: string
  transformation: Transformation
}) {
  const kind = useTransformationKind(transformation.kind)
  return (
    <Flow
      from={
        <FlowNode
          title="Code"
          icon={<Icon name={KIND_ICONS[kind.kind] ?? 'code'} size={32} className="text-muted" />}
        >
          <Properties columns={3}>
            <Property label="Kind">{kind.title}</Property>
            <Code project={project} transformation={transformation} />
          </Properties>
        </FlowNode>
      }
      to={
        <FlowNode
          title="Destination"
          icon={<Icon name="database" size={32} className="text-accent" />}
        >
          <Destination project={project} transformation={transformation} />
        </FlowNode>
      }
    />
  )
}

function Code({ project, transformation }: { project: string; transformation: Transformation }) {
  const kind = useTransformationKind(transformation.kind)
  const source = useCodeSource(transformation.code.kind)
  if (transformation.code.kind === 'workspace') {
    return <WorkspaceCode project={project} code={transformation.code} />
  }
  const pairs = [
    ...schemaPairs(source.settings_schema as JsonSchema, transformation.code as Values, ['kind']),
    // Its main file or folder: the others are not about the code.
    ...schemaPairs(kind.settings_schema as JsonSchema, transformation.settings as Values, [
      'reads',
      'writes',
      'parameters',
    ]),
  ]
  return (
    <>
      {pairs.map(({ label, text }) => (
        <Property key={label} label={label}>
          {text}
        </Property>
      ))}
      {source.secret && transformation.has_code_secret && (
        <Property label={source.secret.label}>Saved</Property>
      )}
    </>
  )
}

function WorkspaceCode({
  project,
  code,
}: {
  project: string
  code: Extract<Transformation['code'], { kind: 'workspace' }>
}) {
  const path = mainFilePath(code.folder, code.main)
  const workspace = useWorkspaceName({ project, id: code.workspace_id })
  return (
    <>
      <Property label="Workspace">{workspace}</Property>
      <Property label="Main file">
        <Link {...workspaceFileLink(project, code.workspace_id, path)}>{path}</Link>
      </Property>
    </>
  )
}

function Destination({
  project,
  transformation,
}: {
  project: string
  transformation: Transformation
}) {
  const { catalog: name, namespace, settings } = transformation
  const { data: catalog } = useQuery(catalogQuery(project, name))
  const others =
    'reads' in settings
      ? [
          { label: 'Also reads', names: settings.reads },
          { label: 'Also writes', names: settings.writes },
        ].filter(({ names }) => names.length > 0)
      : []
  return (
    <Properties columns={3}>
      <Property label="Catalog">
        <Link {...catalogLink(project, name)}>{catalog?.display_name ?? name}</Link>
      </Property>
      <Property label="Default namespace">
        <Link {...namespaceLink(project, name, [namespace])}>{namespace}</Link>
      </Property>
      {others.map(({ label, names }) => (
        <Property key={label} label={label}>
          {names.map((other, index) => (
            <span key={other}>
              {index > 0 && ', '}
              <Link {...catalogLink(project, other)}>{other}</Link>
            </span>
          ))}
        </Property>
      ))}
    </Properties>
  )
}
