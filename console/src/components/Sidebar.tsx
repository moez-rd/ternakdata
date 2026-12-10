import { useQuery } from '@tanstack/react-query'
import { Link, useMatch, useRouterState } from '@tanstack/react-router'
import { useId, useRef, useState, type KeyboardEvent, type ReactNode } from 'react'
import { meQuery } from '../api/me'
import { canManageProject, membersQuery } from '../api/members'
import { projectQuery } from '../api/projects'
import { Button } from './Button'
import { Icon } from './Icon'
import { StatusBadge } from './StatusBadge'

const NAV_GROUP_CLASS =
  'flex flex-col gap-0.5 [&_a]:flex [&_a]:items-center [&_a]:gap-2 [&_a]:rounded-md [&_a]:px-2.5 [&_a]:py-1.5 [&_a]:text-text [&_a]:no-underline [&_a]:transition-colors [&_a]:hover:bg-bg [&_a]:hover:no-underline [&_a]:focus-visible:outline-2 [&_a]:focus-visible:-outline-offset-2 [&_a]:focus-visible:outline-accent max-md:[&_a]:min-h-11 [&_a[data-status=active]]:bg-bg [&_a[data-status=active]]:font-semibold [&_a[data-status=active]]:shadow-[inset_3px_0_0_var(--accent)] [&_a_svg]:text-muted [&_a[data-status=active]_svg]:text-accent'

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
    <aside
      className="sticky top-0 flex h-screen flex-col overflow-y-auto border-r border-border bg-surface max-md:z-10 max-md:h-auto max-md:max-h-screen max-md:border-r-0 max-md:border-b"
      onKeyDown={onKeyDown}
    >
      <div className="flex items-center justify-between gap-4 px-5 py-4 max-md:px-4 max-md:py-2">
        <Link
          to="/projects"
          className="font-bold text-text no-underline hover:no-underline focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-accent"
        >
          Ternakdata
        </Link>
        <Button
          ref={toggle}
          type="button"
          variant="quiet"
          className="hidden max-md:inline-flex max-md:min-h-11"
          aria-expanded={open}
          aria-controls={bodyId}
          onClick={() => setOpenOn(open ? null : pathname)}
        >
          <Icon name={open ? 'close' : 'menu'} />
          Menu
        </Button>
      </div>
      <div
        id={bodyId}
        className="flex flex-1 flex-col gap-5 px-3 pb-4 data-[open=false]:max-md:hidden"
        data-open={open}
      >
        <nav aria-label="Console" className={NAV_GROUP_CLASS}>
          <Link to="/projects">
            <Icon name="projects" />
            Projects
          </Link>
          {me?.auth_enabled && (
            <Link to="/shared">
              <Icon name="shared" />
              Shared with me
            </Link>
          )}
          {me?.auth_enabled && me.is_platform_admin && (
            <Link to="/users">
              <Icon name="users" />
              Users
            </Link>
          )}
          {/* Also without an IdP: their tokens work then too. */}
          {me?.is_platform_admin && (
            <Link to="/service-accounts">
              <Icon name="service-accounts" />
              Service accounts
            </Link>
          )}
        </nav>
        {/* Only once the project has loaded: not for one that does not exist. */}
        {project?.status === 'success' && <ProjectNav slug={project.params.project} />}
        {me?.auth_enabled && (
          <div className="mt-auto flex items-center justify-between gap-3 border-t border-border px-2.5 pt-4 text-muted wrap-anywhere">
            <span title={me.email ?? undefined}>{me.display_name}</span>
            {/* A form post, not fetch: the control plane answers with a redirect to the IdP. */}
            <form method="post" action="/auth/logout">
              <Button type="submit" variant="quiet">
                <Icon name="logout" />
                Log out
              </Button>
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
    <nav aria-label="Project" className="flex flex-col gap-4">
      <p className="m-0 flex items-center justify-between gap-2 border-t border-border px-2.5 pt-4 font-semibold wrap-anywhere">
        <span>{project.display_name}</span> <StatusBadge status={project.status} />
      </p>
      <div className={NAV_GROUP_CLASS}>
        <Link to="/p/$project" params={params} activeOptions={{ exact: true }}>
          <Icon name="overview" />
          Overview
        </Link>
      </div>
      <NavGroup label="Data">
        <Link to="/p/$project/catalogs" params={params}>
          <Icon name="catalogs" />
          Catalogs
        </Link>
        <Link to="/p/$project/query" params={params}>
          <Icon name="query" />
          Query
        </Link>
        <Link to="/p/$project/endpoints" params={params}>
          <Icon name="endpoints" />
          Endpoints
        </Link>
      </NavGroup>
      <NavGroup label="Load and transform">
        <Link to="/p/$project/connections" params={params}>
          <Icon name="connections" />
          Connections
        </Link>
        <Link to="/p/$project/pipelines" params={params}>
          <Icon name="pipelines" />
          Pipelines
        </Link>
        <Link to="/p/$project/transformations" params={params}>
          <Icon name="transformations" />
          Transformations
        </Link>
        <Link to="/p/$project/jobs" params={params}>
          <Icon name="jobs" />
          Jobs
        </Link>
      </NavGroup>
      <NavGroup label="Project">
        <Link to="/p/$project/members" params={params}>
          <Icon name="members" />
          Members
        </Link>
        {canManage && (
          <Link to="/p/$project/settings" params={params}>
            <Icon name="settings" />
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
    <div className={NAV_GROUP_CLASS} role="group" aria-labelledby={id}>
      <p id={id} className="mb-1 px-2.5 text-xs font-semibold text-muted">
        {label}
      </p>
      {children}
    </div>
  )
}
