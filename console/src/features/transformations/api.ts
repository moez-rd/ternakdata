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
  type Environment,
  type Transformation,
  type TransformationCreate,
  type TransformationKind,
  type TransformationRunRequest,
  type TransformationUpdate,
  unwrap,
} from '@/api/client'
import { cancelRun, isActive, projectRunsQuery, replaceRun, runQuery } from '@/features/runs/api'

export const transformationsQuery = (project: string) =>
  queryOptions({
    queryKey: ['projects', project, 'transformations'],
    queryFn: () =>
      unwrap(
        api.GET('/api/v1/projects/{project_slug}/transformations', {
          params: { path: { project_slug: project } },
        }),
      ),
  })

export const transformationQuery = (project: string, slug: string) =>
  queryOptions({
    queryKey: ['projects', project, 'transformations', slug],
    queryFn: () =>
      unwrap(
        api.GET('/api/v1/projects/{project_slug}/transformations/{slug}', {
          params: { path: { project_slug: project, slug } },
        }),
      ),
  })

/** The latest runs. Polls while one of them is still queued or running. */
export const transformationRunsQuery = (project: string, slug: string) =>
  queryOptions({
    queryKey: ['projects', project, 'transformations', slug, 'runs'],
    queryFn: () =>
      unwrap(
        api.GET('/api/v1/projects/{project_slug}/transformations/{slug}/runs', {
          params: { path: { project_slug: project, slug }, query: { limit: 20 } },
        }),
      ),
    refetchInterval: (query) => (query.state.data?.some(isActive) ? 2000 : false),
  })

/** Whether the packages of a version are still being installed. */
export function installing(environment: Environment | null | undefined): boolean {
  return environment?.status === 'queued' || environment?.status === 'building'
}

/** Its published versions, the latest first. Polls while packages are being installed. */
export const transformationVersionsQuery = (project: string, slug: string) =>
  queryOptions({
    queryKey: ['projects', project, 'transformations', slug, 'versions'],
    queryFn: () =>
      unwrap(
        api.GET('/api/v1/projects/{project_slug}/transformations/{slug}/versions', {
          params: { path: { project_slug: project, slug } },
        }),
      ),
    refetchInterval: (query) =>
      query.state.data?.some((version) => installing(version.environment)) ? 3000 : false,
  })

/** One version, with its files, its lockfile and its build log. Polls while it builds. */
export const transformationVersionQuery = (project: string, slug: string, number: number) =>
  queryOptions({
    queryKey: ['projects', project, 'transformations', slug, 'versions', number],
    queryFn: () =>
      unwrap(
        api.GET('/api/v1/projects/{project_slug}/transformations/{slug}/versions/{number}', {
          params: { path: { project_slug: project, slug, number } },
        }),
      ),
    refetchInterval: (query) => (installing(query.state.data?.environment) ? 2000 : false),
  })

/** What publishing now would change: paths added, changed and removed since the latest version. */
export const transformationChangesQuery = (project: string, slug: string) =>
  queryOptions({
    queryKey: ['projects', project, 'transformations', slug, 'changes'],
    queryFn: () =>
      unwrap(
        api.GET('/api/v1/projects/{project_slug}/transformations/{slug}/changes', {
          params: { path: { project_slug: project, slug } },
        }),
      ),
    // Files change in the editor: always read them again.
    staleTime: 0,
  })

/** Publishes the code's workspace folder as the next version, which runs run from then on. */
export function usePublishTransformation(project: string, slug: string) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: () =>
      unwrap(
        api.POST('/api/v1/projects/{project_slug}/transformations/{slug}/versions', {
          params: { path: { project_slug: project, slug } },
        }),
      ),
    onSuccess: (version) => {
      queryClient.setQueryData(transformationVersionsQuery(project, slug).queryKey, (versions) => [
        version,
        ...(versions ?? []),
      ])
      queryClient.setQueryData(transformationQuery(project, slug).queryKey, (transformation) =>
        transformation && { ...transformation, published_version: version.number },
      )
      void queryClient.invalidateQueries({
        queryKey: transformationChangesQuery(project, slug).queryKey,
      })
      return queryClient.invalidateQueries({
        queryKey: transformationsQuery(project).queryKey,
        exact: true,
      })
    },
  })
}

function saved(queryClient: QueryClient, project: string, transformation: Transformation) {
  queryClient.setQueryData(
    transformationQuery(project, transformation.slug).queryKey,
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
        api.POST('/api/v1/projects/{project_slug}/transformations', {
          params: { path: { project_slug: project } },
          body,
        }),
      ),
    onSuccess: (transformation) => saved(queryClient, project, transformation),
  })
}

export function useUpdateTransformation(project: string, slug: string) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (body: TransformationUpdate) =>
      unwrap(
        api.PATCH('/api/v1/projects/{project_slug}/transformations/{slug}', {
          params: { path: { project_slug: project, slug } },
          body,
        }),
      ),
    onSuccess: (transformation) => saved(queryClient, project, transformation),
  })
}

/** For DisplayNameForm: an update of the display name alone. */
export function useRenameTransformation(project: string, slug: string) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (displayName: string) =>
      unwrap(
        api.PATCH('/api/v1/projects/{project_slug}/transformations/{slug}', {
          params: { path: { project_slug: project, slug } },
          body: { display_name: displayName },
        }),
      ),
    onSuccess: (transformation) => saved(queryClient, project, transformation),
  })
}

export function useDeleteTransformation(project: string, slug: string) {
  const queryClient = useQueryClient()
  // Takes the typed slug, as DeleteForm passes it, but the API asks for no confirmation.
  return useMutation<void, Error, string>({
    mutationFn: () =>
      unwrap(
        api.DELETE('/api/v1/projects/{project_slug}/transformations/{slug}', {
          params: { path: { project_slug: project, slug } },
        }),
      ),
    onSuccess: () => {
      queryClient.setQueryData(transformationsQuery(project).queryKey, (transformations) =>
        transformations?.filter((transformation) => transformation.slug !== slug),
      )
      return queryClient.invalidateQueries({
        queryKey: transformationsQuery(project).queryKey,
        exact: true,
      })
    },
  })
}

export function useStartTransformationRun(project: string, slug: string) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (body?: TransformationRunRequest) =>
      unwrap(
        api.POST('/api/v1/projects/{project_slug}/transformations/{slug}/runs', {
          params: { path: { project_slug: project, slug } },
          body,
        }),
      ),
    onSuccess: (run) => {
      // Show the new run at once; polling takes over from there.
      queryClient.setQueryData(transformationRunsQuery(project, slug).queryKey, (runs) => [
        run,
        ...(runs ?? []),
      ])
      queryClient.setQueryData(runQuery(project, run.id).queryKey, run)
      void queryClient.invalidateQueries({ queryKey: projectRunsQuery(project).queryKey, exact: true })
    },
  })
}

export function useCancelTransformationRun(project: string, slug: string) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (runId: string) => cancelRun(project, runId),
    onSuccess: (run) => {
      queryClient.setQueryData(transformationRunsQuery(project, slug).queryKey, (runs) =>
        replaceRun(runs, run),
      )
      queryClient.setQueryData(runQuery(project, run.id).queryKey, run)
      void queryClient.invalidateQueries({ queryKey: projectRunsQuery(project).queryKey, exact: true })
    },
  })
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
