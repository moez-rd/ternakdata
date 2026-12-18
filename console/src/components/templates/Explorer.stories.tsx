import preview from '#.storybook/preview'
import { withRouter } from '#.storybook/router'
import { Icon, type IconName } from '@/components/Icon'
import { Button } from '@/components/ui/Button'
import { Menu, MenuContent, MenuItem, MenuTrigger } from '@/components/ui/Menu'
import { cn } from '@/lib/cn'
import { DailyOrders } from './fixtures'
import { Explorer } from './Explorer'

// The tree itself is TD-35; until then the panel holds a plain list.
const FILES: { name: string; icon: IconName; depth: number; current?: boolean }[] = [
  { name: 'Mine', icon: 'folder-open', depth: 0 },
  { name: 'scratch.sql', icon: 'file', depth: 1 },
  { name: 'Shared', icon: 'folder-open', depth: 0 },
  { name: 'etl', icon: 'folder-open', depth: 1 },
  { name: 'daily_orders.sql', icon: 'file', depth: 2, current: true },
  { name: 'clean_customers.py', icon: 'file', depth: 2 },
  { name: 'reports', icon: 'folder', depth: 1 },
]

function Panel() {
  return (
    <ul className="m-0 flex list-none flex-col p-0 text-sm">
      {FILES.map((file) => (
        <li
          key={file.name}
          aria-current={file.current ? 'page' : undefined}
          style={{ paddingLeft: 8 + file.depth * 18 }}
          className={cn(
            'flex h-7 items-center gap-1.5 rounded-md text-text [&_svg]:text-muted',
            file.current && 'bg-info-bg font-semibold text-info [&_svg]:text-info',
          )}
        >
          <Icon name={file.icon} />
          {file.name}
        </li>
      ))}
    </ul>
  )
}

const create = (
  <Menu>
    <MenuTrigger
      render={
        <Button type="button" variant="quiet" size="sm" iconOnly aria-label="Create" className="size-7 border-transparent" />
      }
    >
      <Icon name="plus" />
    </MenuTrigger>
    <MenuContent className="min-w-40">
      <MenuItem>
        <Icon name="file-new" />
        File
      </MenuItem>
      <MenuItem>
        <Icon name="folder" />
        Folder
      </MenuItem>
      <MenuItem>
        <Icon name="upload" />
        Upload
      </MenuItem>
    </MenuContent>
  </Menu>
)

const meta = preview.meta({
  decorators: [withRouter('/p/sales-analytics/workspaces')],
  parameters: { layout: 'fullscreen' },
  render: () => (
    <Explorer name="storybook" label="Workspace files" title="Workspace" actions={create} panel={<Panel />}>
      <DailyOrders saveState="unsaved" />
    </Explorer>
  ),
})

/**
 * The workspace: files on the left, the open file in an `EditorPage` on the right. Drag the
 * edge or focus it and use the arrow keys to resize; the width is kept in this browser.
 */
export const Workspace = meta.story()
