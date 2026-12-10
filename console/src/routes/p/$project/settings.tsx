import { useSuspenseQuery } from '@tanstack/react-query'
import { createFileRoute, Link, useNavigate } from '@tanstack/react-router'
import { meQuery } from '../../../api/me'
import { useCanManageProject } from '../../../api/members'
import { projectQuery, useDeleteProject, useRenameProject } from '../../../api/projects'
import { DeleteForm } from '../../../components/DeleteForm'
import { DisplayNameForm } from '../../../components/DisplayNameForm'
import { PageHeader } from '../../../components/PageHeader'

export const Route = createFileRoute('/p/$project/settings')({
  component: ProjectSettings,
})

function ProjectSettings() {
  const { project: slug } = Route.useParams()
  const { data: project } = useSuspenseQuery(projectQuery(slug))
  const navigate = useNavigate()
  const rename = useRenameProject(slug)
  const remove = useDeleteProject(slug)
  const { data: me } = useSuspenseQuery(meQuery())
  const canManage = useCanManageProject(slug)

  if (!canManage) {
    return (
      <>
        <PageHeader title="Settings" />
        <p className="text-muted">Only the project's owners change its settings.</p>
      </>
    )
  }
  return (
    <>
      <PageHeader title="Settings" />
      <DisplayNameForm displayName={project.display_name} rename={rename} />
      {me.is_platform_admin && (
        <DeleteForm
          noun="project"
          slug={slug}
          remove={remove}
          onDeleted={() => navigate({ to: '/projects' })}
        >
          <p>
            This deletes the project here and on the catalog server (Lakekeeper). It cannot be
            undone. Delete its{' '}
            <Link to="/p/$project/catalogs" params={{ project: slug }}>
              catalogs
            </Link>{' '}
            first.
          </p>
        </DeleteForm>
      )}
    </>
  )
}
