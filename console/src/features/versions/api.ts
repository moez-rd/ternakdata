import { queryOptions, useMutation, useQueryClient } from '@tanstack/react-query'
import { api, unwrap } from '@/api/client'
import { installing, type VersionOwner } from '@/features/versions/publishedTarget'
import { targetPath, targetRoute } from '@/features/versions/targetRoute'

export { installing, type VersionOwner }

function key({ project, family, id }: VersionOwner) {
  return ['projects', project, family, id] as const
}

/** Its published versions, the latest first. Polls while packages are being installed. */
export const versionsQuery = (owner: VersionOwner) =>
  queryOptions({
    queryKey: [...key(owner), 'versions'],
    queryFn: () =>
      unwrap(
        api.GET(`${targetRoute(owner)}/versions`, { params: { path: targetPath(owner) } }),
      ),
    refetchInterval: (query) =>
      query.state.data?.some((version) => installing(version.environment)) ? 3000 : false,
  })

/** One version, with its files, its lockfile and its build log. Polls while it builds. */
export const versionQuery = (owner: VersionOwner, number: number) =>
  queryOptions({
    queryKey: [...key(owner), 'versions', number],
    queryFn: () =>
      unwrap(
        api.GET(`${targetRoute(owner)}/versions/{number}`, {
          params: { path: { ...targetPath(owner), number } },
        }),
      ),
    refetchInterval: (query) => (installing(query.state.data?.environment) ? 2000 : false),
  })

/** What publishing now would change: paths added, changed and removed since the latest version. */
export const changesQuery = (owner: VersionOwner) =>
  queryOptions({
    queryKey: [...key(owner), 'changes'],
    queryFn: () =>
      unwrap(api.GET(`${targetRoute(owner)}/changes`, { params: { path: targetPath(owner) } })),
    // Files change in the editor: always read them again.
    staleTime: 0,
  })

/** Publishes the code's workspace folder as the next version, which runs run from then on. */
export function usePublish(owner: VersionOwner) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: () =>
      unwrap(
        api.POST(`${targetRoute(owner)}/versions`, { params: { path: targetPath(owner) } }),
      ),
    // The target, its list, its versions and its changes all show the new version.
    onSuccess: () =>
      queryClient.invalidateQueries({ queryKey: ['projects', owner.project, owner.family] }),
  })
}
