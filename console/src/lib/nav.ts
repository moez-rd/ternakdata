import type { LinkProps } from '@tanstack/react-router'
import type { Me } from '@/api/client'
import type { IconName } from '@/components/Icon'

/** What decides who sees an item. */
export interface NavContext {
  me: Me | undefined
  /** The caller may manage the current project (an owner or a platform admin). */
  canManage: boolean
}

export interface NavItem {
  label: string
  icon: IconName
  /** A project item's route takes the project as `$project`. */
  to: LinkProps['to']
  /** Active only on this exact route, not on the routes under it. */
  exact?: boolean
  /** Shown to everyone when left out. */
  show?: (context: NavContext) => boolean
}

export interface NavGroup {
  /** No label for the first group. */
  label?: string
  items: NavItem[]
}

/**
 * The sidebar inside a project. A feature gets its item here when its page exists: no item
 * points at a page still to come. The design is in the "Console redesign" Notion page.
 */
export const PROJECT_NAV: NavGroup[] = [
  {
    items: [
      { label: 'Overview', icon: 'overview', to: '/p/$project', exact: true },
      { label: 'Workspace', icon: 'workspace', to: '/p/$project/workspace' },
    ],
  },
  {
    label: 'Data',
    items: [
      { label: 'Catalog', icon: 'catalog', to: '/p/$project/catalog' },
      { label: 'SQL editor', icon: 'query', to: '/p/$project/sql' },
      { label: 'Data sharing', icon: 'sharing', to: '/p/$project/sharing' },
    ],
  },
  {
    label: 'Pipelines',
    items: [
      { label: 'Connections', icon: 'connections', to: '/p/$project/connections' },
      { label: 'Ingestions', icon: 'ingestions', to: '/p/$project/ingestions' },
      { label: 'Transformations', icon: 'transformations', to: '/p/$project/transformations' },
      { label: 'Jobs', icon: 'jobs', to: '/p/$project/jobs' },
    ],
  },
  {
    label: 'Monitoring',
    items: [{ label: 'Runs', icon: 'runs', to: '/p/$project/runs' }],
  },
  {
    label: 'Project',
    items: [
      { label: 'Members', icon: 'members', to: '/p/$project/members' },
      { label: 'Service accounts', icon: 'service-accounts', to: '/p/$project/service-accounts' },
      {
        label: 'Access',
        icon: 'access',
        to: '/p/$project/access',
        show: ({ canManage }) => canManage,
      },
      {
        label: 'Settings',
        icon: 'settings',
        to: '/p/$project/settings',
        show: ({ canManage }) => canManage,
      },
    ],
  },
]

const authEnabled = ({ me }: NavContext) => me?.auth_enabled ?? false
const platformAdmin = ({ me }: NavContext) => me?.is_platform_admin ?? false

/** The sidebar outside a project, and the account menu's pages. */
export const ACCOUNT_NAV: NavGroup[] = [
  {
    items: [
      { label: 'Projects', icon: 'projects', to: '/projects' },
      { label: 'Shared with me', icon: 'shared', to: '/shared', show: authEnabled },
      { label: 'Connected apps', icon: 'connected-apps', to: '/connected-apps', show: authEnabled },
    ],
  },
  {
    label: 'Platform',
    items: [
      { label: 'Backups', icon: 'backups', to: '/backups', show: platformAdmin },
      // Users and MCP clients come from the IdP: without one there is nothing to list.
      {
        label: 'Users',
        icon: 'users',
        to: '/users',
        show: (context) => authEnabled(context) && platformAdmin(context),
      },
      {
        label: 'MCP clients',
        icon: 'mcp-clients',
        to: '/mcp-clients',
        show: (context) => authEnabled(context) && platformAdmin(context),
      },
    ],
  },
]

/** The groups and items `context` may see; a group left empty is dropped. */
export function visibleNav(groups: NavGroup[], context: NavContext): NavGroup[] {
  return groups
    .map((group) => ({
      ...group,
      items: group.items.filter((item) => item.show?.(context) ?? true),
    }))
    .filter((group) => group.items.length > 0)
}
