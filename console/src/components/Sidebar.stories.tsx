import preview from '#.storybook/preview'
import {
  createMemoryHistory,
  createRootRoute,
  createRouter,
  RouterProvider,
} from '@tanstack/react-router'
import { useState, type ComponentType } from 'react'
import type { Me, Project } from '@/api/client'
import { SidebarMobileBar, SidebarView } from './Sidebar'

const project = (slug: string, display_name: string, status: Project['status'] = 'active'): Project => ({
  id: slug,
  slug,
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
  groups: [],
  is_platform_admin: true,
  auth_enabled: true,
}

const MEMBER: Me = { ...ADMIN, display_name: 'Budi Santoso', is_platform_admin: false }

/** Links need a router: this one only knows the address the story starts on. */
function withRouter(path: string) {
  return function RouterDecorator(Story: ComponentType) {
    const [router] = useState(() =>
      createRouter({
        routeTree: createRootRoute({ component: () => <Story /> }),
        history: createMemoryHistory({ initialEntries: [path] }),
      }),
    )
    return <RouterProvider router={router} />
  }
}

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
      <SidebarMobileBar title="sales-analytics" open={open} onOpenChange={setOpen}>
        <SidebarView {...args} onToggleCollapsed={undefined} onClose={() => setOpen(false)} />
      </SidebarMobileBar>
    )
  },
})
