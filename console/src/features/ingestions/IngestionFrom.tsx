import { Link } from '@tanstack/react-router'
import type { Ingestion } from '@/api/client'
import { workspaceFileLink } from '@/features/workspaces/workspacePaths'
import { sourceText, sourceVolume } from './targetText'

/** What an ingestion reads: a link to its connection, to its volume in the catalog
 * explorer, or to its Python code in the workspace, with the connection it gets. With
 * `title`, the connector's title follows the connection. */
export function IngestionFrom({
  project,
  ingestion,
  title,
}: {
  project: string
  ingestion: Ingestion
  title?: string
}) {
  const volume = sourceVolume(ingestion)
  if (volume) {
    return (
      <Link
        to="/p/$project/catalog/$catalog/namespaces/$namespace/volumes/$volume"
        params={{ project, ...volume }}
      >
        <code className="wrap-anywhere">{sourceText(ingestion)}</code>
      </Link>
    )
  }
  const { connection } = ingestion
  if (ingestion.source.kind === 'python') {
    return (
      <>
        <Link {...workspaceFileLink(project, 'shared', sourceText(ingestion))}>
          <code className="wrap-anywhere">{sourceText(ingestion)}</code>
        </Link>
        {connection && (
          <>
            {' '}
            with{' '}
            <Link to="/p/$project/connections/$connection" params={{ project, connection: connection.id }}>
              {connection.display_name}
            </Link>
          </>
        )}
      </>
    )
  }
  if (!connection) {
    return null
  }
  return (
    <>
      <Link to="/p/$project/connections/$connection" params={{ project, connection: connection.id }}>
        {connection.display_name}
      </Link>
      {title && ` (${title})`}
    </>
  )
}
