import preview from '#.storybook/preview'
import { buttonStyles } from '@/lib/styles'
import { Menu, MenuContent, MenuItem, MenuSeparator, MenuTrigger } from './Menu'

const meta = preview.meta({
  component: Menu,
  render: (args) => (
    <Menu {...args}>
      <MenuTrigger className={buttonStyles('quiet')}>Actions</MenuTrigger>
      <MenuContent>
        <MenuItem>Rename</MenuItem>
        <MenuItem>Copy path</MenuItem>
        <MenuSeparator />
        <MenuItem>Delete</MenuItem>
      </MenuContent>
    </Menu>
  ),
})

export const Closed = meta.story()

export const Open = meta.story({ args: { defaultOpen: true } })
