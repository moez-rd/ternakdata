import { useQuery } from '@tanstack/react-query'
import { Link, useMatch, useNavigate, useRouterState } from '@tanstack/react-router'
import { useEffect, useId, useRef, useState, type ReactNode } from 'react'
import type { Me, Project } from '@/api/client'
import { meQuery } from '@/api/me'
import { canManageProject, membersQuery } from '@/features/projects/api'
import { projectsQuery } from '@/features/projects/api'
import { cn } from '@/lib/cn'
import { useBackupWarnings } from '@/features/backups/api'
import { worstTone, type WarningTone } from '@/features/backups/backups'
import { BackupsDot, BackupsMark } from '@/features/backups/BackupsMark'
import { pickDefaultProject, saveLastProject } from '@/features/projects/lastProject'
import { ACCOUNT_NAV, PROJECT_NAV, visibleNav, type NavContext, type NavItem } from '@/lib/nav'
import { loadSidebarCollapsed, saveSidebarCollapsed } from '@/lib/sidebar'
import { loadTheme, saveTheme, type Theme } from '@/lib/theme'
import { Avatar } from '@/components/Avatar'
import { Icon, type IconName } from '@/components/Icon'
import { Logo } from '@/components/Logo'
import { StatusBadge } from '@/components/StatusBadge'
import { Button } from '@/components/ui/Button'
import { COMBOBOX_FOOTER_ITEM, Combobox } from '@/components/ui/Combobox'
import { Drawer } from '@/components/ui/Drawer'
import {
  Menu,
  MenuContent,
  MenuItem,
  MenuRadioGroup,
  MenuRadioItem,
  MenuSeparator,
  MenuTrigger,
} from '@/components/ui/Menu'
import { Tooltip, TooltipProvider } from '@/components/ui/Tooltip'

/** The project pages that every project has: switching projects stays on the same one. */
const SWITCHABLE_SECTIONS = [
  'catalog',
  'sql',
  'workspace',
  'connections',
  'ingestions',
  'transformations',
  'jobs',
  'runs',
  'sharing',
  'members',
] as const

type SwitchableSection = (typeof SWITCHABLE_SECTIONS)[number]

function currentSection(pathname: string): SwitchableSection | null {
  const match = /^\/p\/[^/]+\/([^/]+)\/?$/.exec(pathname)
  const candidate = match?.[1]
  return SWITCHABLE_SECTIONS.find((section) => section === candidate) ?? null
}

/**
 * The console's only navigation; there is no top bar. On wide screens a column that collapses
 * to an icon rail, remembered in this browser. On small screens a drawer behind a menu button.
 */
export function Sidebar() {
  const { data: me } = useQuery(meQuery())
  const { data: projects } = useQuery(projectsQuery())
  const projectMatch = useMatch({ from: '/p/$project', shouldThrow: false })
  const routeProject = projectMatch?.status === 'success' ? projectMatch.params.project : null
  const { data: members } = useQuery({ ...membersQuery(routeProject ?? ''), enabled: routeProject !== null })
  const backupsTone = worstTone(useBackupWarnings().warnings)
  const pathname = useRouterState({ select: (state) => state.location.pathname })
  const navigate = useNavigate()

  useEffect(() => {
    if (routeProject) {
      saveLastProject(routeProject)
    }
  }, [routeProject])

  const project =
    (routeProject ? projects?.find((candidate) => candidate.id === routeProject) : undefined) ??
    (projects ? pickDefaultProject(projects) : undefined)

  const [collapsed, setCollapsed] = useState(loadSidebarCollapsed)

  function toggleCollapsed() {
    saveSidebarCollapsed(!collapsed)
    setCollapsed(!collapsed)
  }

  // The page the drawer was opened on: going to another page closes it.
  const [drawerOn, setDrawerOn] = useState<string | null>(null)

  function selectProject(next: Project) {
    saveLastProject(next.id)
    const section = currentSection(pathname)
    if (section) {
      void navigate({ to: `/p/$project/${section}`, params: { project: next.id } })
    } else {
      void navigate({ to: '/p/$project', params: { project: next.id } })
    }
  }

  const view = {
    me,
    projects,
    project,
    scope: routeProject ? ('project' as const) : ('account' as const),
    canManage: me !== undefined && members !== undefined && canManageProject(me, members),
    backupsTone,
    onSelectProject: selectProject,
  }

  return (
    <>
      <aside className="sticky top-0 hidden h-screen shrink-0 border-r border-border bg-bg md:flex">
        <SidebarView {...view} collapsed={collapsed} onToggleCollapsed={toggleCollapsed} />
      </aside>
      <SidebarMobileBar
        title={view.scope === 'project' ? project?.display_name : undefined}
        backupsTone={backupsTone}
        open={drawerOn === pathname}
        onOpenChange={(open) => setDrawerOn(open ? pathname : null)}
      >
        <SidebarView {...view} collapsed={false} onClose={() => setDrawerOn(null)} />
      </SidebarMobileBar>
    </>
  )
}

export interface SidebarViewProps {
  me: Me | undefined
  projects: Project[] | undefined
  /** The project in the selector: the current one, or else the last one opened. */
  project: Project | undefined
  /** Inside a project, or on the account and platform pages. */
  scope: 'project' | 'account'
  /** The caller manages the current project (an owner or a platform admin). */
  canManage: boolean
  /** Set while backups need attention: marks their page, and what leads to it. */
  backupsTone?: WarningTone | null
  collapsed: boolean
  /** The collapse button; left out in the drawer. */
  onToggleCollapsed?: () => void
  /** A close button instead, in the drawer. */
  onClose?: () => void
  onSelectProject: (project: Project) => void
}

/** The sidebar's content, with its data passed in: what `Sidebar` shows and Storybook renders. */
export function SidebarView({
  me,
  projects,
  project,
  scope,
  canManage,
  backupsTone = null,
  collapsed,
  onToggleCollapsed,
  onClose,
  onSelectProject,
}: SidebarViewProps) {
  const context: NavContext = { me, canManage }
  const groups = visibleNav(scope === 'project' && project ? PROJECT_NAV : ACCOUNT_NAV, context)
  const projectId = scope === 'project' ? project?.id : undefined
  const hasProjectSelector = Boolean(projects && (projects.length > 0 || me?.is_platform_admin))

  return (
    <TooltipProvider>
      <div
        className={cn(
          'flex h-full min-h-0 flex-col transition-[width] duration-150 motion-reduce:transition-none',
          collapsed ? 'w-14' : 'w-60 max-md:w-full',
        )}
      >
        <div
          className={cn(
            'flex items-center gap-2',
            collapsed ? 'justify-center py-2' : 'justify-between py-3 pr-3 pl-4',
          )}
        >
          {collapsed && onToggleCollapsed ? (
            <Tooltip label="Expand sidebar" side="right">
              <button
                type="button"
                aria-label="Expand sidebar"
                className={cn(RAIL_ITEM, 'group relative text-muted hover:text-text')}
                onClick={onToggleCollapsed}
              >
                <Logo
                  markOnly
                  className="h-8 transition-opacity group-hover:opacity-0 group-focus-visible:opacity-0"
                />
                <Icon
                  name="panel-open"
                  strokeWidth={2}
                  className="pointer-events-none absolute opacity-0 transition-opacity group-hover:opacity-100 group-focus-visible:opacity-100"
                />
              </button>
            </Tooltip>
          ) : project ? (
            <Link
              to="/p/$project"
              params={{ project: project.id }}
              className="rounded-sm focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent"
            >
              <Logo markOnly={collapsed} className={collapsed ? 'h-8' : undefined} />
            </Link>
          ) : (
            <Link
              to="/projects"
              className="rounded-sm focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent"
            >
              <Logo markOnly={collapsed} className={collapsed ? 'h-8' : undefined} />
            </Link>
          )}
          {!collapsed && onToggleCollapsed && (
            <Button
              type="button"
              variant="quiet"
              size="sm"
              iconOnly
              aria-label="Collapse sidebar"
              title="Collapse sidebar"
              className="border-transparent text-muted hover:text-text"
              onClick={onToggleCollapsed}
            >
              <Icon name="panel-close" strokeWidth={2} />
            </Button>
          )}
          {onClose && (
            <Button
              type="button"
              variant="quiet"
              size="sm"
              iconOnly
              aria-label="Close navigation"
              className="size-11 border-transparent text-muted hover:text-text"
              onClick={onClose}
            >
              <Icon name="close" />
            </Button>
          )}
        </div>

        {hasProjectSelector && (
          <div
            className={cn(
              'flex flex-col gap-1 border-y border-border py-2',
              collapsed ? 'items-center px-2' : 'px-3',
            )}
          >
            <ProjectSelector
              projects={projects}
              project={project}
              isAdmin={me?.is_platform_admin ?? false}
              collapsed={collapsed}
              onSelectProject={onSelectProject}
            />
          </div>
        )}

        {/* Search goes here when it is built: it is deferred in the design. */}

        <nav
          aria-label={scope === 'project' ? 'Project' : 'Console'}
          className={cn(
            'flex min-h-0 flex-1 flex-col gap-4 overflow-y-auto py-2',
            collapsed ? 'items-center px-2' : 'px-3',
          )}
        >
          {groups.map((group, index) => (
            <NavGroupView key={group.label ?? index} label={group.label} collapsed={collapsed}>
              {group.items.map((item) => (
                <li key={item.label}>
                  <NavLink
                    item={item}
                    projectId={projectId}
                    tone={item.to === '/backups' ? backupsTone : null}
                    collapsed={collapsed}
                  />
                </li>
              ))}
            </NavGroupView>
          ))}
        </nav>

        <div
          className={cn(
            'flex flex-col gap-1 border-t border-border py-2',
            collapsed ? 'items-center px-2' : 'px-3',
          )}
        >
          {me && (
            <AccountMenu
              me={me}
              scope={scope}
              canManage={canManage}
              backupsTone={backupsTone}
              collapsed={collapsed}
            />
          )}
        </div>
      </div>
    </TooltipProvider>
  )
}

const FOCUS_RING =
  'focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-accent'

/** A square icon-only control in the rail. */
const RAIL_ITEM = cn(
  'flex size-10 items-center justify-center rounded-md transition-colors hover:bg-hover',
  FOCUS_RING,
)

const SIDEBAR_TRIGGER = cn(
  'flex w-full items-center gap-2.5 rounded-md px-2 py-1.5 text-left transition-colors hover:bg-hover data-[popup-open]:bg-bg',
  FOCUS_RING,
)

const NAV_LINK = cn(
  'flex items-center rounded-md text-text no-underline transition-colors hover:bg-hover hover:no-underline [&_svg]:text-muted',
  'data-[status=active]:bg-info-bg data-[status=active]:font-semibold data-[status=active]:text-info data-[status=active]:[&_svg]:text-info',
  FOCUS_RING,
)

function NavGroupView({
  label,
  collapsed,
  children,
}: {
  label: string | undefined
  collapsed: boolean
  children: ReactNode
}) {
  const id = useId()

  return (
    <div role={label ? 'group' : undefined} aria-labelledby={label ? id : undefined}>
      {label &&
        (collapsed ? (
          <>
            <span id={id} className="sr-only">
              {label}
            </span>
            <div aria-hidden="true" className="mx-auto mb-2 h-px w-6 bg-border" />
          </>
        ) : (
          <p id={id} className="mb-1 px-2.5 text-xs font-semibold text-muted">
            {label}
          </p>
        ))}
      <ul className="m-0 flex list-none flex-col gap-0.5 p-0">{children}</ul>
    </div>
  )
}

function NavLink({
  item,
  projectId,
  tone,
  collapsed,
}: {
  item: NavItem
  projectId: string | undefined
  /** Set while the page needs attention. */
  tone: WarningTone | null
  collapsed: boolean
}) {
  const link = (
    <Link
      to={item.to}
      params={(projectId ? { project: projectId } : {}) as never}
      activeOptions={{ exact: item.exact ?? false }}
      aria-label={collapsed ? `${item.label}${tone ? ', needs attention' : ''}` : undefined}
      className={cn(
        NAV_LINK,
        collapsed ? 'relative size-8 justify-center' : 'h-8 gap-2.5 px-2.5 max-md:h-11',
      )}
    >
      <Icon name={item.icon} strokeWidth={2} />
      {!collapsed && item.label}
      {tone && (collapsed ? <BackupsDot tone={tone} /> : <BackupsMark tone={tone} />)}
    </Link>
  )

  return collapsed ? (
    <Tooltip label={item.label} side="right">
      {link}
    </Tooltip>
  ) : (
    link
  )
}

function Initial({ name, className }: { name: string; className?: string }) {
  return (
    <span
      aria-hidden="true"
      className={cn(
        'grid size-6 shrink-0 place-items-center rounded-md bg-border text-xs font-semibold text-accent uppercase',
        className,
      )}
    >
      {name.trim().charAt(0) || '?'}
    </span>
  )
}

function ProjectSelector({
  projects,
  project,
  isAdmin,
  collapsed,
  onSelectProject,
}: {
  projects: Project[] | undefined
  project: Project | undefined
  isAdmin: boolean
  collapsed: boolean
  onSelectProject: (project: Project) => void
}) {
  if (!projects) {
    return null
  }

  if (projects.length === 0) {
    if (!isAdmin) {
      return null
    }
    const create = (
      <Link
        to="/projects/new"
        aria-label={collapsed ? 'Create project' : undefined}
        className={cn(
          NAV_LINK,
          collapsed ? 'size-8 justify-center' : 'h-8 gap-2.5 px-2.5',
        )}
      >
        <Icon name="plus" strokeWidth={2} />
        {!collapsed && 'Create project'}
      </Link>
    )
    return collapsed ? (
      <Tooltip label="Create project" side="right">
        {create}
      </Tooltip>
    ) : (
      create
    )
  }

  const name = project?.display_name ?? 'Select a project'

  return (
    <Combobox
      items={projects}
      value={project ?? null}
      onValueChange={onSelectProject}
      itemToLabel={(item) => item.display_name}
      itemKey={(item) => item.id}
      renderItem={(item) => (
        <span className="flex min-w-0 items-center gap-2">
          <Initial name={item.display_name} />
          <span className="truncate">{item.display_name}</span>
          {item.status !== 'active' && <StatusBadge status={item.status} />}
        </span>
      )}
      trigger={
        collapsed ? (
          <Initial name={name} className="size-7" />
        ) : (
          <>
            <Initial name={name} className="size-7" />
            <span className="flex min-w-0 flex-1 flex-col text-left">
              <span className="text-xs text-muted">Project</span>
              <span className="truncate text-sm font-semibold text-text">{name}</span>
            </span>
            <Icon name="chevrons-up-down" className="text-muted" />
          </>
        )
      }
      triggerLabel={`Project: ${name}`}
      triggerClassName={collapsed ? RAIL_ITEM : SIDEBAR_TRIGGER}
      filterLabel="Filter projects"
      empty="No matching projects"
      side={collapsed ? 'right' : 'bottom'}
      footer={(close) => (
        <>
          <Link to="/projects" className={COMBOBOX_FOOTER_ITEM} onClick={close}>
            <Icon name="projects" />
            All projects
          </Link>
          {isAdmin && (
            <Link to="/projects/new" className={COMBOBOX_FOOTER_ITEM} onClick={close}>
              <Icon name="plus" />
              Create project
            </Link>
          )}
        </>
      )}
    />
  )
}

const BACKUPS_NEED_ATTENTION = 'backups need attention'

const THEMES: { theme: Theme; label: string; icon: IconName }[] = [
  { theme: 'system', label: 'System', icon: 'theme-system' },
  { theme: 'light', label: 'Light', icon: 'theme-light' },
  { theme: 'dark', label: 'Dark', icon: 'theme-dark' },
]

function AccountMenu({
  me,
  scope,
  canManage,
  backupsTone,
  collapsed,
}: {
  me: Me
  scope: 'project' | 'account'
  canManage: boolean
  backupsTone: WarningTone | null
  collapsed: boolean
}) {
  const navigate = useNavigate()
  const [theme, setTheme] = useState(loadTheme)
  const logout = useRef<HTMLFormElement>(null)
  const role = me.is_platform_admin
    ? 'Platform admin'
    : scope === 'project'
      ? canManage
        ? 'Owner'
        : 'Member'
      : undefined
  const pages = visibleNav(ACCOUNT_NAV, { me, canManage }).flatMap((group) => group.items)

  return (
    <>
      <Menu>
        <MenuTrigger
          aria-label={
            collapsed
              ? `Account, ${me.display_name}${backupsTone ? `, ${BACKUPS_NEED_ATTENTION}` : ''}`
              : undefined
          }
          className={collapsed ? RAIL_ITEM : SIDEBAR_TRIGGER}
        >
          <span className="relative inline-flex">
            <Avatar name={me.display_name} picture={me.picture} />
            {backupsTone && <BackupsDot tone={backupsTone} />}
          </span>
          {!collapsed && (
            <>
              <span className="flex min-w-0 flex-1 flex-col">
                <span className="truncate text-sm font-semibold text-text">{me.display_name}</span>
                {role && <span className="truncate text-xs text-muted">{role}</span>}
              </span>
              {backupsTone && <span className="sr-only">, {BACKUPS_NEED_ATTENTION}</span>}
              <Icon name="more" className="text-muted" />
            </>
          )}
        </MenuTrigger>
        <MenuContent
          side={collapsed ? 'right' : 'top'}
          className="max-h-[var(--available-height)] min-w-56"
        >
          <div className="flex flex-col px-3 py-1.5">
            <span className="text-sm font-semibold text-text">{me.display_name}</span>
            {me.email && <span className="text-xs text-muted">{me.email}</span>}
          </div>
          <MenuSeparator />
          <p className="m-0 px-3 py-1 text-xs font-semibold text-muted">Theme</p>
          <MenuRadioGroup
            value={theme}
            onValueChange={(next: Theme) => {
              saveTheme(next)
              setTheme(next)
            }}
          >
            {THEMES.map((option) => (
              <MenuRadioItem key={option.theme} value={option.theme}>
                <span className="flex items-center gap-2">
                  <Icon name={option.icon} className="text-muted" />
                  {option.label}
                </span>
                {theme === option.theme && <Icon name="check" className="text-accent" />}
              </MenuRadioItem>
            ))}
          </MenuRadioGroup>
          <MenuSeparator />
          {pages.map((page) => (
            <MenuItem key={page.label} onClick={() => void navigate({ to: page.to })}>
              <Icon name={page.icon} className="text-muted" />
              {page.label}
              {backupsTone && page.to === '/backups' && <BackupsMark tone={backupsTone} />}
            </MenuItem>
          ))}
          {me.auth_enabled && (
            <>
              <MenuSeparator />
              <MenuItem onClick={() => logout.current?.requestSubmit()}>
                <Icon name="logout" className="text-muted" />
                Log out
              </MenuItem>
            </>
          )}
        </MenuContent>
      </Menu>
      {/* A form post, not fetch: the control plane answers with a redirect to the IdP. */}
      <form ref={logout} method="post" action="/auth/logout" hidden />
    </>
  )
}

/** Small screens: a menu button and the page's project above the page, the sidebar in a drawer. */
export function SidebarMobileBar({
  title,
  backupsTone = null,
  open,
  onOpenChange,
  children,
}: {
  title: string | undefined
  backupsTone?: WarningTone | null
  open: boolean
  onOpenChange: (open: boolean) => void
  children: ReactNode
}) {
  return (
    <>
      <div className="sticky top-0 z-10 flex h-(--mobile-bar) items-center gap-2 border-b border-border bg-bg px-2 md:hidden">
        <Button
          type="button"
          variant="quiet"
          iconOnly
          aria-label={`Open navigation${backupsTone ? `, ${BACKUPS_NEED_ATTENTION}` : ''}`}
          aria-expanded={open}
          className="size-11 border-transparent"
          onClick={() => onOpenChange(true)}
        >
          <span className="relative inline-flex">
            <Icon name="menu" />
            {backupsTone && <BackupsDot tone={backupsTone} />}
          </span>
        </Button>
        {title ? (
          <span className="truncate font-semibold">{title}</span>
        ) : (
          <Logo className="h-6" />
        )}
      </div>
      <Drawer open={open} onOpenChange={onOpenChange} title="Navigation">
        {children}
      </Drawer>
    </>
  )
}
