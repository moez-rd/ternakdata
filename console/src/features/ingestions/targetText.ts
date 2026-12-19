import type { Ingestion } from '@/api/client'

/** Where an ingestion writes, as text: `catalog.namespace` for tables, or for files the
 * folder's logical path, `volume://catalog/namespace/volume/folder/`. */
export function targetText(ingestion: Ingestion): string {
  if (ingestion.volume) {
    return `volume://${ingestion.catalog}/${ingestion.namespace}/${ingestion.volume}/${ingestion.folder}`
  }
  return `${ingestion.catalog}.${ingestion.namespace}`
}
