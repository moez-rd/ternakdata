import type { VersionOwner } from '@/features/versions/publishedTarget'

const ROUTES = {
  ingestions: '/api/v1/projects/{project_id}/ingestions/{ingestion_id}',
  transformations: '/api/v1/projects/{project_id}/transformations/{transformation_id}',
  jobs: '/api/v1/projects/{project_id}/jobs/{job_id}',
} as const

/** The API route of a target, or of the job whose own file it is: its runs, versions and
 * changes are below it. */
export function targetRoute({ family }: VersionOwner) {
  return ROUTES[family]
}

/** The path parameters of any of these routes: each reads only its own. */
export function targetPath({ project, id }: VersionOwner) {
  return { project_id: project, ingestion_id: id, transformation_id: id, job_id: id }
}
