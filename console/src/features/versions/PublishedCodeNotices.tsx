import type { ReactNode } from 'react'
import { Banner } from '@/components/ui/Banner'
import { installing } from '@/features/versions/api'
import type { PublishedCode } from '@/features/versions/usePublishedCode'

/** Why the target does not run yet: no published version, or its packages not installed.
 * `versions` links to its Versions tab. */
export function PublishedCodeNotices({
  code,
  current,
  canManage,
  versions,
}: {
  code: PublishedCode
  current: number | null
  canManage: boolean
  versions: ReactNode
}) {
  return (
    <>
      {code.unpublished && (
        <Banner tone="info" className="mb-0">
          Runs run the version an owner published last, and none is published yet.{' '}
          {canManage ? 'Publish the folder to run it.' : 'Ask a project owner to publish the folder.'}
        </Banner>
      )}
      {installing(code.packages) && (
        <Banner tone="info" role="status" className="mb-0">
          Installing the packages of version {current}: it runs once they are.
        </Banner>
      )}
      {code.packages?.status === 'failed' && (
        <Banner tone="fail" role="status" className="mb-0">
          The packages of version {current} could not be installed, so it cannot run. Its build
          log in {versions} says why.{' '}
          {canManage ? 'Publish again to install them again.' : 'Ask a project owner to publish again.'}
        </Banner>
      )}
    </>
  )
}
