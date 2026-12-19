import { Link } from '@tanstack/react-router'
import type { Ingestion } from '@/api/client'
import { targetText } from './targetText'

/** Where an ingestion writes; for files, a link to the folder in the catalog explorer. */
export function IngestionTarget({ project, ingestion }: { project: string; ingestion: Ingestion }) {
  const text = <code className="wrap-anywhere">{targetText(ingestion)}</code>
  if (!ingestion.volume) {
    return text
  }
  return (
    <Link
      to="/p/$project/catalog/$catalog/namespaces/$namespace/volumes/$volume"
      params={{
        project,
        catalog: ingestion.catalog,
        namespace: ingestion.namespace,
        volume: ingestion.volume,
      }}
      search={ingestion.folder ? { path: ingestion.folder } : {}}
    >
      {text}
    </Link>
  )
}
