import { useQuery } from '@tanstack/react-query'
import { Link, useMatch, useRouterState } from '@tanstack/react-router'
import { useId, useRef, useState, type KeyboardEvent, type ReactNode } from 'react'
import { meQuery } from '../api/me'
import { canManageProject, membersQuery } from '../api/members'
import { projectQuery } from '../api/projects'
import { StatusBadge } from './StatusBadge'

/**
 * The console's navigation: the pages for everyone, then the open project's pages, then
 * who is logged in. On a narrow window it folds away behind a Menu button.
 */
export function Sidebar() {
  const { data: me } = useQuery(meQuery())
  const project = useMatch({ from: '/p/$project', shouldThrow: false })
  const pathname = useRouterState({ select: (state) => state.location.pathname })
  // The page the menu was opened on: going to another page closes it.
  const [openOn, setOpenOn] = useState<string | null>(null)
  const open = openOn === pathname
  const toggle = useRef<HTMLButtonElement>(null)
  const bodyId = useId()

  function onKeyDown(event: KeyboardEvent) {
    if (event.key === 'Escape' && open) {
      setOpenOn(null)
      toggle.current?.focus()
    }
  }

  return (
    <aside className="sidebar" onKeyDown={onKeyDown}>
      <div className="sidebar-head">
        <Link to="/projects" className="brand">
          Ternakdata
        </Link>
        <button
          ref={toggle}
          type="button"
          className="menu-toggle button-quiet"
          aria-expanded={open}
          aria-controls={bodyId}
          onClick={() => setOpenOn(open ? null : pathname)}
        >
          Menu
        </button>
      </div>
      <div id={bodyId} className="sidebar-body" data-open={open}>
        <nav aria-label="Console" className="nav-group">
          <Link to="/projects">Projects</Link>
          {me?.auth_enabled && <Link to="/shared">Shared with me</Link>}
          {me?.auth_enabled && me.is_platform_admin && <Link to="/users">Users</Link>}
          {/* Also without an IdP: their tokens work then too. */}
          {me?.is_platform_admin && <Link to="/service-accounts">Service accounts</Link>}
        </nav>
        {/* Only once the project has loaded: not for one that does not exist. */}
        {project?.status === 'success' && <ProjectNav slug={project.params.project} />}
        {me?.auth_enabled && (
          <div className="sidebar-foot">
            <span title={me.email ?? undefined}>{me.display_name}</span>
            {/* A form post, not fetch: the control plane answers with a redirect to the IdP. */}
            <form method="post" action="/auth/logout">
              <button type="submit" className="button-quiet">
                Log out
              </button>
            </form>
          </div>
        )}
      </div>
    </aside>
  )
}

function ProjectNav({ slug }: { slug: string }) {
  const { data: project } = useQuery(projectQuery(slug))
  const { data: me } = useQuery(meQuery())
  const { data: members } = useQuery(membersQuery(slug))
  if (!project) {
    return null
  }
  const canManage = me !== undefined && members !== undefined && canManageProject(me, members)
  const params = { project: slug }

  return (
    <nav aria-label="Project" className="nav-project">
      <p className="nav-project-head">
        <span>{project.display_name}</span> <StatusBadge status={project.status} />
      </p>
      <div className="nav-group">
        <Link to="/p/$project" params={params} activeOptions={{ exact: true }}>
          Overview
        </Link>
      </div>
      <NavGroup label="Data">
        <Link to="/p/$project/catalogs" params={params}>
          Catalogs
        </Link>
        <Link to="/p/$project/query" params={params}>
          Query
        </Link>
        <Link to="/p/$project/endpoints" params={params}>
          Endpoints
        </Link>
      </NavGroup>
      <NavGroup label="Load and transform">
        <Link to="/p/$project/connections" params={params}>
          Connections
        </Link>
        <Link to="/p/$project/pipelines" params={params}>
          Pipelines
        </Link>
        <Link to="/p/$project/transformations" params={params}>
          Transformations
        </Link>
        <Link to="/p/$project/jobs" params={params}>
          Jobs
        </Link>
      </NavGroup>
      <NavGroup label="Project">
        <Link to="/p/$project/members" params={params}>
          Members
        </Link>
        {canManage && (
          <Link to="/p/$project/settings" params={params}>
            Settings
          </Link>
        )}
      </NavGroup>
    </nav>
  )
}

function NavGroup({ label, children }: { label: string; children: ReactNode }) {
  const id = useId()

  return (
    <div className="nav-group" role="group" aria-labelledby={id}>
      <p id={id} className="nav-label">
        {label}
      </p>
      {children}
    </div>
  )
}
