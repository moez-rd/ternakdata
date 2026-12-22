import type { Ingestion, IngestionCreate, IngestionSource } from '@/api/client'
import type { Item } from '../connections/items'
import type { Values } from '../../lib/jsonSchema'
import type { PythonSource } from './pythonSource'

/** What an ingestion reads. */
export type ReadsFrom = 'connection' | 'volume' | 'python'

/** What the create and edit forms of an ingestion hold. */
export interface IngestionValues {
  /** null until typed: then it follows what the ingestion reads. */
  displayName: string | null
  from: ReadsFrom
  /** The id of the connection it reads, or that its Python code gets; '' for none. */
  connection: string
  /** The volume it reads files of, as catalog.namespace.volume. */
  sourceVolume: string
  /** What a connector or the volume source reads, without its kind. */
  source: Values
  python: PythonSource
  catalog: string
  /** For tables; null until typed. */
  namespace: string | null
  /** For files: the volume, as namespace.volume, and the folder in it. */
  volume: string
  folder: string
}

const IDENTIFIER = /^[A-Za-z_][A-Za-z0-9_]*$/

/** Whether `text` is a SQL identifier, as the API takes for a namespace. */
export function isIdentifier(text: string): boolean {
  return IDENTIFIER.test(text) && text.length <= 63
}

/** A name for SQL from a title: "Shop DB" becomes "shop_db". */
export function identifierOf(title: string): string {
  const name = title.toLowerCase().replace(/[^a-z0-9_]+/g, '_').replace(/^_+|_+$/g, '')
  return (/^[0-9]/.test(name) ? `_${name}` : name).slice(0, 63)
}

/** `title`, or if another ingestion has it, with the first free number after it. */
export function freeName(title: string, taken: readonly string[]): string {
  const used = new Set(taken.map((name) => name.toLowerCase()))
  let name = title
  for (let number = 2; used.has(name.toLowerCase()); number++) {
    name = `${title} ${number}`
  }
  return name
}

/** An ingestion as the edit form opens with it. */
export function valuesOf(ingestion: Ingestion): IngestionValues {
  const { kind, ...source } = ingestion.source as Values
  const from = kind === 'python' ? 'python' : kind === 'volume' ? 'volume' : 'connection'
  const { volume, ...items } = source
  return {
    displayName: ingestion.display_name,
    from,
    connection: ingestion.connection?.id ?? '',
    sourceVolume: from === 'volume' ? String(volume) : '',
    source: from === 'volume' ? items : from === 'python' ? {} : source,
    python:
      ingestion.source.kind === 'python'
        ? {
            folder: ingestion.source.folder,
            main: ingestion.source.main,
            function: ingestion.source.function,
          }
        : { folder: '', main: '', function: 'source' },
    catalog: ingestion.catalog,
    namespace: ingestion.namespace,
    volume: ingestion.volume ? `${ingestion.namespace}.${ingestion.volume}` : '',
    folder: ingestion.folder.replace(/\/$/, ''),
  }
}

/** The request that creates an ingestion of `values`, or changes one to them. `kind` is that
 * of the connection it reads, and `files` whether it copies files into a volume. */
export function requestOf(
  values: IngestionValues & { displayName: string; namespace: string },
  kind: string | undefined,
  files: boolean,
): IngestionCreate {
  const { from } = values
  const [namespace, volume] = values.volume.split('.')
  return {
    display_name: values.displayName,
    connection_id: from === 'volume' ? null : values.connection || null,
    source: (from === 'python'
      ? { ...values.python, kind: 'python' }
      : from === 'volume'
        ? { ...values.source, kind: 'volume', volume: values.sourceVolume }
        : { ...values.source, kind }) as IngestionSource,
    catalog: values.catalog,
    namespace: files ? namespace : values.namespace,
    volume: files ? volume : null,
    folder: files ? values.folder : '',
  }
}

/** Where `request` writes, as text: `catalog.namespace`, or a volume folder's logical path. */
export function placeOf(
  request: Pick<IngestionCreate, 'catalog' | 'namespace' | 'volume' | 'folder'>,
): string {
  if (!request.volume) {
    return `${request.catalog}.${request.namespace}`
  }
  const folder = (request.folder ?? '').replace(/^\/+|\/+$/g, '')
  return `volume://${request.catalog}/${request.namespace}/${request.volume}/${folder && `${folder}/`}`
}

/** The names of what is copied, by how: "Merged by key" to the tables merged. */
export function itemsByMode(items: readonly Item[]): { label: string; names: string[] }[] {
  const labels = { merge: 'Merged by key', append: 'Rows added', replace: 'Copied whole' }
  const groups = Object.entries(labels).map(([mode, label]) => ({
    label,
    names: items.filter((item) => item.mode === mode).map((item) => item.name),
  }))
  // Files have no mode.
  groups.push({
    label: 'Copied',
    names: items.filter((item) => item.mode === undefined).map((item) => item.name),
  })
  return groups.filter((group) => group.names.length > 0)
}

/** A set of files to load, for a folder of a volume: into a table named after the folder. */
export function loadedFolder(volume: string, folder: string): Item {
  const path = folder.replace(/^\/+|\/+$/g, '')
  const last = path.split('/').pop() || volume.split('.').pop() || ''
  return {
    name: identifierOf(last) || 'files',
    path,
    glob: '**',
    format: 'csv',
    mode: 'append',
    primary_key: [],
  }
}
