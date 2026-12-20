import { useQuery } from '@tanstack/react-query'
import { installing, versionsQuery, type VersionOwner } from '@/features/versions/api'

/**
 * Whether a target whose code is published in versions can run: only once an owner published
 * a version, and its packages are installed. `published` is false for code that is not
 * published (it always runs as it is).
 */
export function usePublishedCode(owner: VersionOwner, published: boolean, current: number | null) {
  const versions = useQuery({ ...versionsQuery(owner), enabled: published })
  const unpublished = published && current === null
  const packages = versions.data?.find((version) => version.number === current)?.environment
  return {
    unpublished,
    packages,
    unrunnable: unpublished || installing(packages) || packages?.status === 'failed',
    /** Why Run is disabled, as its title. */
    why: unpublished
      ? 'Publish a version first: runs run the published code'
      : installing(packages) || packages?.status === 'failed'
        ? 'The packages of the published version are not installed'
        : undefined,
  }
}

export type PublishedCode = ReturnType<typeof usePublishedCode>
