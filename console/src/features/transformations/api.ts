import {
  type QueryClient,
  queryOptions,
  useMutation,
  useQueryClient,
  useSuspenseQuery,
} from '@tanstack/react-query'
import {
  api,
  type CodeSource,
  type Transformation,
  type TransformationCreate,
  type TransformationKind,
  type TransformationRunRequest,
  type TransformationUpdate,
  unwrap,
} from '@/api/client'
import { isActive, useCancelListRun } from '@/features/runs/api'
import { recordStartedRun, targetRunsKey } from '@/features/runs/runCache'

export const transformationsQuery = (project: string) =>
  queryOptions({
    queryKey: ['projects', project, 'transformations'],
    queryFn: () =>
      unwrap(
        api.GET('/api/v1/projects/{project_id}/transformations', {
          params: { path: { project_id: project } },
        }),
      ),
  })

export const transformationQuery = (project: string, id: string) =>
  queryOptions({
    queryKey: ['projects', project, 'transformations', id],
    queryFn: () =>
      unwrap(
        api.GET('/api/v1/projects/{project_id}/transformations/{transformation_id}', {
          params: { path: { project_id: project, transformation_id: id } },
        }),
      ),
  })

/** The latest runs. Polls while one of them is still queued or running. */
export const transformationRunsQuery = (project: string, id: string) =>
  queryOptions({
    queryKey: targetRunsKey({ project, family: 'transformations', id }),
    queryFn: () =>
      unwrap(
        api.GET('/api/v1/projects/{project_id}/transformations/{transformation_id}/runs', {
          params: { path: { project_id: project, transformation_id: id }, query: { limit: 20 } },
        }),
      ),
    refetchInterval: (query) => (query.state.data?.some(isActive) ? 2000 : false),
  })

function saved(queryClient: QueryClient, project: string, transformation: Transformation) {
  queryClient.setQueryData(
    transformationQuery(project, transformation.id).queryKey,
    transformation,
  )
  return queryClient.invalidateQueries({
    queryKey: transformationsQuery(project).queryKey,
    exact: true,
  })
}

export function useCreateTransformation(project: string) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (body: TransformationCreate) =>
      unwrap(
        api.POST('/api/v1/projects/{project_id}/transformations', {
          params: { path: { project_id: project } },
          body,
        }),
      ),
    onSuccess: (transformation) => saved(queryClient, project, transformation),
  })
}

export function useUpdateTransformation(project: string, id: string) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (body: TransformationUpdate) =>
      unwrap(
        api.PATCH('/api/v1/projects/{project_id}/transformations/{transformation_id}', {
          params: { path: { project_id: project, transformation_id: id } },
          body,
        }),
      ),
    onSuccess: (transformation) => saved(queryClient, project, transformation),
  })
}

/** For DisplayNameForm: an update of the display name alone. */
export function useRenameTransformation(project: string, id: string) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (displayName: string) =>
      unwrap(
        api.PATCH('/api/v1/projects/{project_id}/transformations/{transformation_id}', {
          params: { path: { project_id: project, transformation_id: id } },
          body: { display_name: displayName },
        }),
      ),
    onSuccess: (transformation) => saved(queryClient, project, transformation),
  })
}

export function useDeleteTransformation(project: string, id: string) {
  const queryClient = useQueryClient()
  // Takes the typed name, as DeleteForm passes it, but the API asks for no confirmation.
  return useMutation<void, Error, string>({
    mutationFn: () =>
      unwrap(
        api.DELETE('/api/v1/projects/{project_id}/transformations/{transformation_id}', {
          params: { path: { project_id: project, transformation_id: id } },
        }),
      ),
    onSuccess: () => {
      queryClient.setQueryData(transformationsQuery(project).queryKey, (transformations) =>
        transformations?.filter((transformation) => transformation.id !== id),
      )
      return queryClient.invalidateQueries({
        queryKey: transformationsQuery(project).queryKey,
        exact: true,
      })
    },
  })
}

export function useStartTransformationRun(project: string, id: string) {
  const queryClient = useQueryClient()
  const listKey = targetRunsKey({ project, family: 'transformations', id })
  return useMutation({
    mutationFn: (body?: TransformationRunRequest) =>
      unwrap(
        api.POST('/api/v1/projects/{project_id}/transformations/{transformation_id}/runs', {
          params: { path: { project_id: project, transformation_id: id } },
          body,
        }),
      ),
    onSuccess: (run) => recordStartedRun(queryClient, project, listKey, run),
  })
}

export function useCancelTransformationRun(project: string, id: string) {
  return useCancelListRun(project, targetRunsKey({ project, family: 'transformations', id }))
}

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
