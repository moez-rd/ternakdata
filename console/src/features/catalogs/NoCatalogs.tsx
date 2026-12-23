import { useCanManageProject } from '@/features/projects/api'

/** What a tree of catalogs says when it has none to show. A member is not told whether the
 * project has any: only that they may read none. */
export function NoCatalogs({ project }: { project: string }) {
  const canManage = useCanManageProject(project)
  return (
    <p className="m-0 px-2 text-muted">
      {canManage ? 'No catalogs yet.' : 'There is no catalog you may read. Ask a project owner for access.'}
    </p>
  )
}
