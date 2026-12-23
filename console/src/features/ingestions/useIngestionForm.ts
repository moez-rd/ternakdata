import { useQueries, useQuery, useSuspenseQuery, type QueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import type { Catalog, Connection, Connector, Ingestion, SourceConnector } from '@/api/client'
import { catalogsQuery, volumesQuery } from '@/features/catalogs/api'
import {
  connectionsQuery,
  connectorsQuery,
  readsSource,
  volumeConnector,
  volumeSourceQuery,
} from '@/features/connections/api'
import type { Item } from '@/features/connections/items'
import { objectOf } from '@/features/grants/grants'
import { useGrantOffer } from '@/features/grants/useGrantOffer'
import { ingestionsQuery } from '@/features/ingestions/api'
import {
  loadedFolder,
  requestOf,
  valuesOf,
  type IngestionValues,
  type ReadsFrom,
} from '@/features/ingestions/ingestionForm'
import { newPythonSource, pythonSourceProblem } from '@/features/ingestions/pythonSource'
import { newSource, sourceProblem } from '@/features/ingestions/sources'
import { serviceAccountsQuery } from '@/features/service-accounts/api'
import { workspacesQuery } from '@/features/workspaces/api'
import { sharedWorkspaceId } from '@/features/workspaces/workspacePaths'
import { freeName, identifierOf, isIdentifier } from '@/lib/names'

/** What a route loads before it shows the form. */
export function loadIngestionForm(queryClient: QueryClient, project: string) {
  return Promise.all([
    queryClient.ensureQueryData(connectionsQuery(project)),
    queryClient.ensureQueryData(workspacesQuery(project)),
    queryClient.ensureQueryData(catalogsQuery(project)),
    queryClient.ensureQueryData(ingestionsQuery(project)),
    queryClient.ensureQueryData(serviceAccountsQuery(project)),
    queryClient.ensureQueryData(connectorsQuery),
    queryClient.ensureQueryData(volumeSourceQuery),
  ])
}

/** What a new ingestion starts from: a folder of a volume, when the catalog explorer sent it. */
export interface IngestionStart {
  /** As catalog.namespace.volume. */
  volume?: string
  path?: string
}

/**
 * The state of the form that creates an ingestion, or changes `saved`: its values, what they
 * may be, why a section is not finished, and the request they make. The sections in
 * IngestionSections.tsx show it.
 */
export function useIngestionForm(
  project: string,
  saved: Ingestion | null,
  start: IngestionStart = {},
) {
  const { data: connections } = useSuspenseQuery(connectionsQuery(project))
  const { data: connectors } = useSuspenseQuery(connectorsQuery)
  const { data: volumeSource } = useSuspenseQuery(volumeSourceQuery)
  const { data: catalogs } = useSuspenseQuery(catalogsQuery(project))
  const { data: ingestions } = useSuspenseQuery(ingestionsQuery(project))
  const { data: accounts } = useSuspenseQuery(serviceAccountsQuery(project))
  const { data: workspaces } = useSuspenseQuery(workspacesQuery(project))
  const volumeReader = volumeConnector(volumeSource)
  const [values, setValues] = useState(() =>
    saved
      ? valuesOf(saved)
      : {
          ...newValues(connections, connectors, catalogs, volumeReader, start),
          python: newPythonSource(sharedWorkspaceId(workspaces)),
        },
  )
  const { from } = values
  const connection = connections.find((c) => c.id === values.connection)
  /** What reads the source; none for Python code, or before a connection is picked. */
  const connector =
    from === 'volume'
      ? volumeReader
      : from === 'connection'
        ? readerOf(connection, connectors)
        : undefined
  const files = connector?.reads === 'files'

  const usable = catalogs.filter((c) => c.status === 'active' || c.sql_name === values.catalog)
  const active = catalogs.some((c) => c.status === 'active' && c.sql_name === values.catalog)
  const readable = useQueries({
    queries: usable.map((c) => ({
      ...volumesQuery(project, c.sql_name),
      enabled: from === 'volume',
    })),
  })
  const sourceVolumes = withChosen(
    readable.flatMap((query) =>
      (query.data ?? []).map((v) => `${v.catalog}.${v.namespace}.${v.name}`),
    ),
    values.sourceVolume,
  )
  const writable = useQuery({
    ...volumesQuery(project, values.catalog),
    enabled: files && values.catalog !== '',
  })
  const volumes = withChosen(
    (writable.data ?? []).map((v) => `${v.namespace}.${v.name}`),
    values.volume,
  )
  const loadingVolumes = {
    source: from === 'volume' && readable.some((query) => query.isPending),
    destination: files && writable.isPending,
  }

  const sourceVolume = values.sourceVolume || (sourceVolumes[0] ?? '')
  const title =
    (from === 'connection'
      ? connection?.display_name
      : from === 'volume'
        ? sourceVolume.split('.')[2]
        : values.python.main.split('/').pop()?.replace(/\.py$/, '')) ?? ''
  const suggestedName = title && freeName(title, ingestions.map((i) => i.display_name))
  const filled = {
    ...values,
    sourceVolume,
    volume: values.volume || (volumes[0] ?? ''),
    displayName: values.displayName ?? suggestedName,
    namespace: values.namespace ?? identifierOf(title),
  }

  const placeProblem = files
    ? filled.volume
      ? null
      : loadingVolumes.destination
        ? 'wait for the volumes to load'
        : 'pick a catalog that has a volume, or create one'
    : isIdentifier(filled.namespace)
      ? null
      : 'name the namespace with letters, digits and underscores'

  const problems = {
    source:
      from === 'connection' && !connector
        ? 'create a connection first'
        : from === 'volume' && !sourceVolume
          ? loadingVolumes.source
            ? 'wait for the volumes to load'
            : 'create a volume to read first'
          : null,
    data:
      from === 'python'
        ? pythonSourceProblem(values.python)
        : connector
          ? sourceProblem(connector, values.source)
          : null,
    destination: placeProblem ?? (values.runAs ? null : 'pick the service account it runs as'),
  }

  const request = requestOf(filled, connector?.kind, files)
  const offer = useGrantOffer(
    project,
    values.runAs,
    placeProblem || !active
      ? null
      : objectOf(request.catalog, request.namespace, '', request.volume ?? ''),
  )

  function change(changed: Partial<IngestionValues>) {
    setValues((current) => ({ ...current, ...changed }))
  }

  /** Reads something else: the source picked before does not fit it. */
  function readFrom(next: ReadsFrom) {
    const first = readableOf(connections, connectors)[0]
    const reader =
      next === 'volume' ? volumeReader : next === 'connection' ? readerOf(first, connectors) : null
    change({
      from: next,
      connection: next === 'connection' ? (first?.id ?? '') : '',
      source: reader ? newSource(reader) : {},
    })
  }

  /** Reads another connection. A saved ingestion moves only to one of the same kind, which may
   * have the same tables, so it keeps its source. */
  function readConnection(id: string) {
    const next = connections.find((c) => c.id === id)
    const reader = from === 'connection' && !saved ? readerOf(next, connectors) : undefined
    change({ connection: id, ...(reader && { source: newSource(reader) }) })
  }

  return {
    project,
    saved,
    values: filled,
    /** The values as typed, without what is suggested for the empty ones. */
    typed: values,
    change,
    readFrom,
    readConnection,
    connector,
    connection,
    /** The workspace its Python code is in. */
    workspace: workspaces.find((w) => w.id === values.python.workspace_id),
    connectors,
    /** The connections it can read, or for Python code, that the code can get. */
    connections:
      from === 'python'
        ? connections
        : readableOf(connections, connectors).filter((c) => !saved || c.kind === saved.source.kind),
    catalogs: usable,
    sourceVolumes,
    volumes,
    loadingVolumes,
    /** The service account it runs as, once picked. */
    runAs: accounts.find((account) => account.id === values.runAs),
    files,
    /** The tables, resources or sets of files it copies; unknown for Python code. */
    items: connector ? ((values.source[connector.source_items] ?? []) as Item[]) : [],
    problems,
    /** The first problem of any section. */
    problem: problems.source ?? problems.data ?? problems.destination,
    request,
    /** To give the account it runs as write access to where it writes. */
    offer,
  }
}

export type IngestionForm = ReturnType<typeof useIngestionForm>

function newValues(
  connections: Connection[],
  connectors: Connector[],
  catalogs: Catalog[],
  volumeReader: SourceConnector,
  start: IngestionStart,
): Omit<IngestionValues, 'python'> {
  const first = readableOf(connections, connectors)[0]
  const reader = start.volume ? undefined : readerOf(first, connectors)
  return {
    displayName: null,
    from: start.volume ? 'volume' : 'connection',
    connection: reader ? first.id : '',
    sourceVolume: start.volume ?? '',
    source: start.volume
      ? { [volumeReader.source_items]: [loadedFolder(start.volume, start.path ?? '')] }
      : reader
        ? newSource(reader)
        : {},
    catalog: catalogs.find((c) => c.status === 'active')?.sql_name ?? '',
    namespace: null,
    volume: '',
    folder: '',
    runAs: '',
  }
}

/** The connections an ingestion reads through their connector; any serves Python code. */
function readableOf(connections: Connection[], connectors: Connector[]): Connection[] {
  return connections.filter((c) => readerOf(c, connectors) !== undefined)
}

function readerOf(
  connection: Connection | undefined,
  connectors: Connector[],
): SourceConnector | undefined {
  const connector = connectors.find((c) => c.kind === connection?.kind)
  return connector && readsSource(connector) ? connector : undefined
}

/** The names to pick from, with the chosen one even before they load or once it is gone. */
function withChosen(names: string[], chosen: string): string[] {
  return chosen && !names.includes(chosen) ? [chosen, ...names] : names
}
