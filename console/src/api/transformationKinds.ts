import { queryOptions, useSuspenseQuery } from '@tanstack/react-query'
import { api, unwrap, type CodeSource, type TransformationKind } from '@/api/client'

/** Every kind of transformation, with the JSON Schemas of its settings and run requests. */
export const transformationKindsQuery = queryOptions({
  queryKey: ['transformation-kinds'],
  queryFn: () => unwrap(api.GET('/api/v1/transformation-kinds')),
  // They change only with a new control plane.
  staleTime: Infinity,
})

/** Every kind of code source, with the JSON Schema of its settings and its secret. */
export const codeSourcesQuery = queryOptions({
  queryKey: ['code-sources'],
  queryFn: () => unwrap(api.GET('/api/v1/code-sources')),
  staleTime: Infinity,
})

/** The transformation kind of `kind`. Load transformationKindsQuery in the loader first. */
export function useTransformationKind(kind: string): TransformationKind {
  const { data: kinds } = useSuspenseQuery(transformationKindsQuery)
  const found = kinds.find((k) => k.kind === kind)
  if (!found) {
    throw new Error(`The control plane has no transformation kind ${kind}`)
  }
  return found
}

/** The code source of `kind`. Load codeSourcesQuery in the loader first. */
export function useCodeSource(kind: string): CodeSource {
  const { data: sources } = useSuspenseQuery(codeSourcesQuery)
  const found = sources.find((s) => s.kind === kind)
  if (!found) {
    throw new Error(`The control plane has no code source ${kind}`)
  }
  return found
}
