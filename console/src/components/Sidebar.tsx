import { useQuery } from '@tanstack/react-query'
import { Link, useMatch, useNavigate, useRouterState } from '@tanstack/react-router'
import { useEffect, useId, useRef, useState, type KeyboardEvent, type ReactNode } from 'react'
import type { Project } from '@/api/client'
import { meQuery } from '@/api/me'
import { canManageProject, membersQuery } from '@/api/members'
import { projectsQuery } from '@/api/projects'
import { pickDefaultProject, saveLastProject } from '@/lib/lastProject'
import { buttonStyles } from '@/lib/styles'
import { Icon } from '@/components/Icon'
import { Logo } from '@/components/Logo'
import { StatusBadge } from '@/components/StatusBadge'
import { Button } from '@/components/ui/Button'
import {
  Menu,
  MenuContent,
  MenuItem,
  MenuRadioGroup,
  MenuRadioItem,
  MenuSeparator,
  MenuTrigger,
} from '@/components/ui/Menu'
import { Separator } from '@/components/ui/Separator'

const NAV_GROUP_CLASS =
  'flex flex-col gap-0.5 [&_a]:flex [&_a]:items-center [&_a]:gap-2 [&_a]:rounded-md [&_a]:px-2.5 [&_a]:py-1.5 [&_a]:text-text [&_a]:no-underline [&_a]:transition-colors [&_a]:hover:bg-bg [&_a]:hover:no-underline [&_a]:focus-visible:outline-2 [&_a]:focus-visible:-outline-offset-2 [&_a]:focus-visible:outline-accent max-md:[&_a]:min-h-11 [&_a[data-status=active]]:bg-bg [&_a[data-status=active]]:font-semibold [&_a[data-status=active]]:shadow-[inset_3px_0_0_var(--accent)] [&_a_svg]:text-muted [&_a[data-status=active]_svg]:text-accent'

const SWITCHABLE_SECTIONS = [
  'catalogs',
  'query',
  'workspaces',
  'connections',
  'ingestions',
  'transformations',
  'jobs',
  'sharing',
  'members',
] as const

type SwitchableSection = (typeof SWITCHABLE_SECTIONS)[number]

/** Extracts a top-level project section from the current pathname so switching projects
 * can land on the same section when safe. */
function currentSection(pathname: string): SwitchableSection | null {
  const match = /^\/p\/[^/]+\/([^/]+)\/?$/.exec(pathname)
  const candidate = match?.[1]
  return SWITCHABLE_SECTIONS.find((section) => section === candidate) ?? null
}

/**
 * The console's navigation: project switcher and project pages at the top, global pages
 * and the signed-in user at the bottom. On a narrow window it folds behind a Menu button.
 */
export function Sidebar() {
  const { data: me } = useQuery(meQuery())
  const { data: projects } = useQuery(projectsQuery())
  const projectMatch = useMatch({ from: '/p/$project', shouldThrow: false })
  const pathname = useRouterState({ select: (state) => state.location.pathname })
  // The page the menu was opened on: going to another page closes it.
  const [openOn, setOpenOn] = useState<string | null>(null)
  const open = openOn === pathname
  const toggle = useRef<HTMLButtonElement>(null)
  const bodyId = useId()

  const routeSlug = projectMatch?.status === 'success' ? projectMatch.params.project : null
  useEffect(() => {
    if (routeSlug) {
      saveLastProject(routeSlug)
    }
  }, [routeSlug])

  const activeProject =
    (routeSlug ? projects?.find((project) => project.slug === routeSlug) : undefined) ??
    (projects ? pickDefaultProject(projects) : undefined)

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
        {activeProject ? (
          <Link
            to="/p/$project"
            params={{ project: activeProject.slug }}
            className="rounded-sm focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent"
          >
            <Logo />
          </Link>
        ) : (
          <Link
            to="/projects"
            className="rounded-sm focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent"
          >
            <Logo />
          </Link>
        )}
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
        {projects && (
          <ProjectSwitcher
            projects={projects}
            active={activeProject}
            pathname={pathname}
            isAdmin={me?.is_platform_admin ?? false}
          />
        )}
        {activeProject && <ProjectNav slug={activeProject.slug} />}
        <div className="mt-auto flex flex-col gap-3 pt-2">
          <Separator />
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
            {me?.auth_enabled && (
              <Link to="/connected-apps">
                <Icon name="connected-apps" />
                Connected apps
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
            {/* Agents sign in through the IdP: without one, there is nothing to register. */}
            {me?.auth_enabled && me.is_platform_admin && (
              <Link to="/mcp-clients">
                <Icon name="mcp-clients" />
                MCP clients
              </Link>
            )}
          </nav>
          {me?.auth_enabled && (
            <>
              <Separator />
              <div className="flex flex-col gap-2 px-2.5">
                <span
                  className="truncate text-sm font-medium text-text"
                  title={me.email ?? undefined}
                >
                  {me.display_name}
                </span>
                {/* A form post, not fetch: the control plane answers with a redirect to the IdP. */}
                <form method="post" action="/auth/logout">
                  <Button type="submit" variant="quiet" className="w-full justify-start">
                    <Icon name="logout" />
                    Log out
                  </Button>
                </form>
              </div>
            </>
          )}
        </div>
      </div>
    </aside>
  )
}

function ProjectSwitcher({
  projects,
  active,
  pathname,
  isAdmin,
}: {
  projects: Project[]
  active: Project | undefined
  pathname: string
  isAdmin: boolean
}) {
  const navigate = useNavigate()

  if (!active) {
    if (!isAdmin) {
      return null
    }
    return (
      <Link to="/projects/new" className={buttonStyles('quiet', 'w-full justify-start')}>
        <Icon name="plus" />
        New project
      </Link>
    )
  }

  function selectProject(slug: string) {
    saveLastProject(slug)
    const section = currentSection(pathname)
    if (section) {
      void navigate({ to: `/p/$project/${section}`, params: { project: slug } })
    } else {
      void navigate({ to: '/p/$project', params: { project: slug } })
    }
  }

  return (
    <Menu>
      <MenuTrigger className="flex w-full items-center justify-between gap-2 rounded-md border border-border bg-bg px-2.5 py-2 text-left text-sm font-semibold text-text transition-colors hover:border-border-field focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent data-[popup-open]:border-accent">
        <span className="flex min-w-0 items-center gap-2">
          <span className="truncate">{active.display_name}</span>
          {active.status !== 'active' && <StatusBadge status={active.status} />}
        </span>
        <Icon name="chevron-down" className="text-muted" />
      </MenuTrigger>
      <MenuContent>
        <MenuRadioGroup value={active.slug} onValueChange={selectProject}>
          {projects.map((project) => (
            <MenuRadioItem key={project.id} value={project.slug}>
              <span className="flex min-w-0 items-center gap-2">
                <span className="truncate">{project.display_name}</span>
                {project.status !== 'active' && <StatusBadge status={project.status} />}
              </span>
              {project.slug === active.slug && <Icon name="check" className="text-accent" />}
            </MenuRadioItem>
          ))}
        </MenuRadioGroup>
        <MenuSeparator />
        <MenuItem onClick={() => void navigate({ to: '/projects' })}>
          <Icon name="projects" className="text-muted" />
          All projects
        </MenuItem>
        {isAdmin && (
          <MenuItem onClick={() => void navigate({ to: '/projects/new' })}>
            <Icon name="plus" className="text-muted" />
            New project
          </MenuItem>
        )}
      </MenuContent>
    </Menu>
  )
}

function ProjectNav({ slug }: { slug: string }) {
  const { data: me } = useQuery(meQuery())
  const { data: members } = useQuery(membersQuery(slug))
  const canManage = me !== undefined && members !== undefined && canManageProject(me, members)
  const params = { project: slug }

  return (
    <nav aria-label="Project" className="flex flex-col gap-4">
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
      </NavGroup>
      <NavGroup label="Build">
        <Link to="/p/$project/workspaces" params={params}>
          <Icon name="workspaces" />
          Workspaces
        </Link>
        <Link to="/p/$project/connections" params={params}>
          <Icon name="connections" />
          Connections
        </Link>
        <Link to="/p/$project/ingestions" params={params}>
          <Icon name="ingestions" />
          Ingestions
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
      <div className={NAV_GROUP_CLASS}>
        <Link to="/p/$project/sharing" params={params}>
          <Icon name="sharing" />
          Data sharing
        </Link>
      </div>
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
