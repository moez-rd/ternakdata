import { queryOptions, useMutation, useQueryClient } from '@tanstack/react-query'
import { api, unwrap } from '@/api/client'
import { installing, type VersionOwner } from '@/features/versions/publishedTarget'

export { installing, type VersionOwner }

function key({ project, family, id }: VersionOwner) {
  return ['projects', project, family, id] as const
}

/** The path of either family's routes: the one it is not reads only its own parameter. */
function path({ project, id }: VersionOwner) {
  return { path: { project_id: project, ingestion_id: id, transformation_id: id } }
}

/** Its published versions, the latest first. Polls while packages are being installed. */
export const versionsQuery = (owner: VersionOwner) =>
  queryOptions({
    queryKey: [...key(owner), 'versions'],
    queryFn: () =>
      unwrap(
        owner.family === 'ingestions'
          ? api.GET('/api/v1/projects/{project_id}/ingestions/{ingestion_id}/versions', {
              params: path(owner),
            })
          : api.GET('/api/v1/projects/{project_id}/transformations/{transformation_id}/versions', {
              params: path(owner),
            }),
      ),
    refetchInterval: (query) =>
      query.state.data?.some((version) => installing(version.environment)) ? 3000 : false,
  })

/** One version, with its files, its lockfile and its build log. Polls while it builds. */
export const versionQuery = (owner: VersionOwner, number: number) =>
  queryOptions({
    queryKey: [...key(owner), 'versions', number],
    queryFn: () => {
      const params = { path: { ...path(owner).path, number } }
      return unwrap(
        owner.family === 'ingestions'
          ? api.GET('/api/v1/projects/{project_id}/ingestions/{ingestion_id}/versions/{number}', {
              params,
            })
          : api.GET('/api/v1/projects/{project_id}/transformations/{transformation_id}/versions/{number}', {
              params,
            }),
      )
    },
    refetchInterval: (query) => (installing(query.state.data?.environment) ? 2000 : false),
  })

/** What publishing now would change: paths added, changed and removed since the latest version. */
export const changesQuery = (owner: VersionOwner) =>
  queryOptions({
    queryKey: [...key(owner), 'changes'],
    queryFn: () =>
      unwrap(
        owner.family === 'ingestions'
          ? api.GET('/api/v1/projects/{project_id}/ingestions/{ingestion_id}/changes', {
              params: path(owner),
            })
          : api.GET('/api/v1/projects/{project_id}/transformations/{transformation_id}/changes', {
              params: path(owner),
            }),
      ),
    // Files change in the editor: always read them again.
    staleTime: 0,
  })

/** Publishes the code's workspace folder as the next version, which runs run from then on. */
export function usePublish(owner: VersionOwner) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: () =>
      unwrap(
        owner.family === 'ingestions'
          ? api.POST('/api/v1/projects/{project_id}/ingestions/{ingestion_id}/versions', {
              params: path(owner),
            })
          : api.POST('/api/v1/projects/{project_id}/transformations/{transformation_id}/versions', {
              params: path(owner),
            }),
      ),
    // The target, its list, its versions and its changes all show the new version.
    onSuccess: () =>
      queryClient.invalidateQueries({ queryKey: ['projects', owner.project, owner.family] }),
  })
}
