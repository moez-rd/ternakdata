import { useSuspenseQuery } from '@tanstack/react-query'
import type { ReactNode } from 'react'
import { TemplateHeader } from '@/components/templates/TemplateHeader'
import { Banner } from '@/components/ui/Banner'
import { waitingChangesQuery } from '@/features/grants/api'
import { losersOf } from '@/features/grants/grants'
import { useCanManageProject } from '@/features/projects/api'
import { useProjectCrumb } from '@/features/projects/useProjectCrumb'

/** A list of the Access page; for anyone but owners, who may not fetch it, a sentence. */
export function OwnersOnly({ project, children }: { project: string; children: ReactNode }) {
  const crumb = useProjectCrumb(project)
  if (useCanManageProject(project)) {
    return children
  }
  return (
    <div className="flex max-w-[640px] flex-col gap-5 px-8 pt-6 pb-12 max-md:px-4">
      <TemplateHeader breadcrumb={[crumb, { label: 'Access' }]} title="Access" />
      <p className="m-0 text-muted">Only the project&apos;s owners see and change who has access.</p>
    </div>
  )
}

/** Says that some changes, of grants, groups or people, are saved but do not work yet. */
export function WaitingChanges({ project }: { project: string }) {
  const { data: changes } = useSuspenseQuery(waitingChangesQuery(project))
  if (changes.length === 0) {
    return null
  }
  const losing = losersOf(changes)
  return (
    <Banner
      tone="warn"
      role="status"
      className="mb-0"
      title={
        changes.length === 1
          ? '1 change of access is not applied yet'
          : `${changes.length} changes of access are not applied yet`
      }
    >
      The catalog server did not take {changes.length === 1 ? 'it' : 'them'}. This is tried again
      until it works.
      {losing && ` Until then, nothing new runs as ${losing}: no queries, no runs.`}
    </Banner>
  )
}
