import preview from '#.storybook/preview'
import { withRouter } from '#.storybook/router'
import { useState } from 'react'
import type { Me, Project } from '@/api/client'
import { SidebarMobileBar, SidebarView } from './Sidebar'

const project = (id: string, display_name: string, status: Project['status'] = 'active'): Project => ({
  id,
  display_name,
  status,
  status_message: null,
  created_at: '2026-11-03T00:00:00Z',
  updated_at: '2026-11-03T00:00:00Z',
})

const PROJECTS = [
  project('sales-analytics', 'sales-analytics'),
  project('marketing', 'marketing', 'provisioning'),
  project('warehouse-ops', 'warehouse-ops'),
]

const ADMIN: Me = {
  user_id: 'u1',
  username: 'ayu',
  display_name: 'Ayu Pratama',
  email: 'ayu@example.com',
  picture: null,
  groups: [],
  is_platform_admin: true,
  auth_enabled: true,
}

const MEMBER: Me = { ...ADMIN, display_name: 'Budi Santoso', is_platform_admin: false }

const meta = preview.meta({
  component: SidebarView,
  decorators: [withRouter('/p/sales-analytics/ingestions')],
  render: (args) => (
    <div className="flex h-[760px] w-fit border border-border bg-surface">
      <SidebarView {...args} />
    </div>
  ),
  args: {
    me: ADMIN,
    projects: PROJECTS,
    project: PROJECTS[0],
    scope: 'project',
    canManage: true,
    collapsed: false,
    onToggleCollapsed: () => {},
    onSelectProject: () => {},
  },
})

/** Inside a project, as a platform admin; the current page is Ingestions. */
export const Expanded = meta.story()

/** The icon rail: each link has its label as `aria-label` and a tooltip. */
export const Collapsed = meta.story({ args: { collapsed: true } })

/** A member who does not manage the project: no Settings. */
export const Member = meta.story({ args: { me: MEMBER, canManage: false } })

/** Outside a project: the account pages, and the platform pages for an admin. */
export const AccountScope = meta.story({
  decorators: [withRouter('/projects')],
  args: { scope: 'account' },
})

/** Without an IdP: no sharing with people, no connected apps, no log out. */
export const WithoutSignIn = meta.story({
  args: { me: { ...ADMIN, auth_enabled: false }, scope: 'account' },
  decorators: [withRouter('/projects')],
})

/** Backups failed: a mark on their page, and a dot on the account button. */
export const BackupsFailed = meta.story({
  decorators: [withRouter('/projects')],
  args: { scope: 'account', backupsTone: 'fail' },
})

/** Backups are off, in the icon rail. */
export const BackupsOffCollapsed = meta.story({
  decorators: [withRouter('/projects')],
  args: { scope: 'account', backupsTone: 'warn', collapsed: true },
})

/** A platform admin before the first project. */
export const NoProjects = meta.story({
  args: { projects: [], project: undefined, scope: 'account' },
  decorators: [withRouter('/projects')],
})

/** Small screens: the menu button above the page opens the sidebar in a drawer. */
export const Drawer = meta.story({
  render: (args) => {
    const [open, setOpen] = useState(true)
    return (
      <SidebarMobileBar
        title="sales-analytics"
        backupsTone={args.backupsTone}
        open={open}
        onOpenChange={setOpen}
      >
        <SidebarView {...args} onToggleCollapsed={undefined} onClose={() => setOpen(false)} />
      </SidebarMobileBar>
    )
  },
})
