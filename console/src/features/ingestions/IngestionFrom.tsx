import { Link } from '@tanstack/react-router'
import type { Ingestion } from '@/api/client'
import { sourceText, sourceVolume } from './targetText'

/** What an ingestion reads: a link to its connection, or to its volume in the catalog
 * explorer. With `title`, the connector's title follows the connection. */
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
  const connection = ingestion.connection ?? ''
  return (
    <>
      <Link to="/p/$project/connections/$connection" params={{ project, connection }}>
        {connection}
      </Link>
      {title && ` (${title})`}
    </>
  )
}
