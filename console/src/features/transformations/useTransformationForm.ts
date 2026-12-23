import { useSuspenseQuery, type QueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import type { Transformation, TransformationKind } from '@/api/client'
import { catalogsQuery } from '@/features/catalogs/api'
import { objectOf } from '@/features/grants/grants'
import { useGrantOffer } from '@/features/grants/useGrantOffer'
import { serviceAccountsQuery } from '@/features/service-accounts/api'
import {
  codeSourcesQuery,
  transformationKindsQuery,
  transformationsQuery,
} from '@/features/transformations/api'
import { acceptsMain } from '@/features/transformations/kinds'
import {
  codeProblem,
  newCode,
  newSettings,
  requestOf,
  settingsProblem,
  titleOf,
  valuesOf,
  type TransformationValues,
} from '@/features/transformations/transformationForm'
import { workspacesQuery } from '@/features/workspaces/api'
import { sharedWorkspaceId } from '@/features/workspaces/workspacePaths'
import { freeName, isIdentifier } from '@/lib/names'

/** What a route loads before it shows the form. */
export function loadTransformationForm(queryClient: QueryClient, project: string) {
  return Promise.all([
    queryClient.ensureQueryData(catalogsQuery(project)),
    queryClient.ensureQueryData(transformationsQuery(project)),
    queryClient.ensureQueryData(serviceAccountsQuery(project)),
    queryClient.ensureQueryData(workspacesQuery(project)),
    queryClient.ensureQueryData(transformationKindsQuery),
    queryClient.ensureQueryData(codeSourcesQuery),
  ])
}

/**
 * The state of the form that creates a transformation, or changes `saved`: its values, what
 * they may be, why a section is not finished, and the request they make. The sections in
 * TransformationSections.tsx show it.
 */
export function useTransformationForm(project: string, saved: Transformation | null) {
  const { data: kinds } = useSuspenseQuery(transformationKindsQuery)
  const { data: sources } = useSuspenseQuery(codeSourcesQuery)
  const { data: catalogs } = useSuspenseQuery(catalogsQuery(project))
  const { data: transformations } = useSuspenseQuery(transformationsQuery(project))
  const { data: accounts } = useSuspenseQuery(serviceAccountsQuery(project))
  const { data: workspaces } = useSuspenseQuery(workspacesQuery(project))
  const shared = sharedWorkspaceId(workspaces)
  const active = catalogs.filter((c) => c.status === 'active')
  const [values, setValues] = useState(() =>
    saved
      ? valuesOf(saved)
      : newValues(kinds[0], newCode(sources[0], shared), active[0]?.sql_name ?? ''),
  )
  const kind = kinds.find((k) => k.kind === values.kind) ?? kinds[0]
  const source = sources.find((s) => s.kind === values.code.kind) ?? sources[0]
  const title = titleOf(values)
  const filled = {
    ...values,
    displayName:
      values.displayName ?? (title && freeName(title, transformations.map((t) => t.display_name))),
  }

  const problems = {
    code: codeProblem(values),
    settings: settingsProblem(values),
    destination: !isIdentifier(values.namespace)
      ? 'name the namespace with letters, digits and underscores'
      : values.runAs
        ? null
        : 'pick the service account it runs as',
  }

  const writable =
    active.some((c) => c.sql_name === values.catalog) && isIdentifier(values.namespace)
  const offer = useGrantOffer(
    project,
    values.runAs,
    writable ? objectOf(values.catalog, values.namespace, '', '') : null,
  )

  function change(changed: Partial<TransformationValues>) {
    setValues((current) => ({ ...current, ...changed }))
  }

  /** Runs another kind of code: its settings start anew, and a main file it cannot run is
   * picked again. */
  function changeKind(next: string) {
    const { main } = values.code
    const keeps = typeof main !== 'string' || acceptsMain(next, main)
    change({
      kind: next,
      settings: newSettings(kinds.find((k) => k.kind === next) ?? kinds[0]),
      ...(!keeps && { code: { ...values.code, main: '' } }),
    })
  }

  /** Takes the code from another kind of place. */
  function changeSource(next: string) {
    const source = sources.find((s) => s.kind === next) ?? sources[0]
    change({ code: newCode(source, shared), secret: '' })
  }

  return {
    project,
    saved,
    values: filled,
    /** The values as typed, without the name suggested for an empty one. */
    typed: values,
    change,
    changeKind,
    changeSource,
    kind,
    kinds,
    source,
    sources,
    /** The workspace its code is in, if it comes from one. */
    workspace: workspaces.find((w) => w.id === values.code.workspace_id),
    /** The catalogs it can write to. */
    catalogs: catalogs.filter((c) => c.status === 'active' || c.sql_name === values.catalog),
    /** The service account it runs as, once picked. */
    runAs: accounts.find((account) => account.id === values.runAs),
    problems,
    /** The first problem of any section. */
    problem: problems.code ?? problems.settings ?? problems.destination,
    request: requestOf(filled),
    /** To give the account it runs as write access to its default namespace. */
    offer,
  }
}

export type TransformationForm = ReturnType<typeof useTransformationForm>

function newValues(
  kind: TransformationKind,
  code: TransformationValues['code'],
  catalog: string,
): TransformationValues {
  return {
    displayName: null,
    kind: kind.kind,
    code,
    secret: '',
    removeSecret: false,
    settings: newSettings(kind),
    catalog,
    namespace: 'analytics',
    runAs: '',
  }
}
