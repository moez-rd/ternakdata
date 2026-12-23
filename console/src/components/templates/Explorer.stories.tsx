import preview from '#.storybook/preview'
import { withRouter } from '#.storybook/router'
import { useState } from 'react'
import { Icon } from '@/components/Icon'
import { Button } from '@/components/ui/Button'
import { Menu, MenuContent, MenuItem, MenuTrigger } from '@/components/ui/Menu'
import { Tree, type TreeItem } from '@/components/ui/Tree'
import { DailyOrders } from './fixtures'
import { Explorer } from './Explorer'

const file = (path: string): TreeItem => ({ id: path, label: path.split('/').at(-1) ?? path, icon: 'file' })
const folder = (path: string, children: TreeItem[]): TreeItem => ({
  id: path,
  label: path.replace(/\/$/, '').split('/').at(-1) ?? path,
  icon: 'folder',
  openIcon: 'folder-open',
  children,
})

const FILES: TreeItem[] = [
  folder('Mine/', [file('Mine/scratch.sql')]),
  folder('Shared/', [
    folder('Shared/etl/', [file('Shared/etl/daily_orders.sql'), file('Shared/etl/clean_customers.py')]),
    folder('Shared/reports/', [file('Shared/reports/weekly.ipynb')]),
  ]),
]

function Panel() {
  const [expanded, setExpanded] = useState<Set<string>>(new Set(['Mine/', 'Shared/', 'Shared/etl/']))
  return (
    <Tree label="Files" items={FILES} expanded={expanded} onExpandedChange={setExpanded} selected="Shared/etl/daily_orders.sql" />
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
  decorators: [withRouter('/p/sales-analytics/workspace')],
  parameters: { layout: 'fullscreen' },
  render: () => (
    <Explorer name="storybook" label="Workspace files" title="Workspace" views={[{ label: 'Files', actions: create, panel: <Panel /> }]}>
      <DailyOrders saveState="unsaved" />
    </Explorer>
  ),
})

/**
 * The workspace: files on the left, the open file in an `EditorPage` on the right. Drag the
 * edge or focus it and use the arrow keys to resize; the width is kept in this browser.
 */
export const Workspace = meta.story()
