import type { Ingestion } from '@/api/client'
import { mainFilePath } from '@/features/versions/publishedTarget'

/** Where an ingestion writes, as text: `catalog.namespace` for tables, or for files the
 * folder's logical path, `volume://catalog/namespace/volume/folder/`. */
export function targetText(ingestion: Ingestion): string {
  if (ingestion.volume) {
    return `volume://${ingestion.catalog}/${ingestion.namespace}/${ingestion.volume}/${ingestion.folder}`
  }
  return `${ingestion.catalog}.${ingestion.namespace}`
}

/** The volume an ingestion reads files of, as catalog, namespace and name; null for one that
 * reads a connection. */
export function sourceVolume(
  ingestion: Ingestion,
): { catalog: string; namespace: string; volume: string } | null {
  if (ingestion.connection !== null || !('volume' in ingestion.source)) {
    return null
  }
  const [catalog, namespace, volume] = ingestion.source.volume.split('.')
  return { catalog, namespace, volume }
}

/** What an ingestion reads, as text: its connection, the logical path of its volume, or for
 * Python code the path of its main file in its workspace. */
export function sourceText(ingestion: Ingestion): string {
  if (ingestion.source.kind === 'python') {
    return mainFilePath(ingestion.source.folder, ingestion.source.main)
  }
  const volume = sourceVolume(ingestion)
  if (!volume) {
    return ingestion.connection?.display_name ?? ''
  }
  return `volume://${volume.catalog}/${volume.namespace}/${volume.volume}/`
}
