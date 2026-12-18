import preview from '#.storybook/preview'
import { Icon } from '@/components/Icon'
import { Button } from './Button'
import { EmptyState } from './EmptyState'

const meta = preview.meta({
  component: EmptyState,
  args: { title: 'No connections' },
})

export const TitleOnly = meta.story()

export const WithAction = meta.story({
  args: {
    children: 'A connection is how to reach a system to copy data from. Ingestions use them.',
    action: (
      <Button type="button" variant="quiet">
        <Icon name="plus" />
        Create connection
      </Button>
    ),
  },
})

/** For people who cannot create: a sentence saying who can, in place of the action. */
export const NoPermission = meta.story({
  args: { children: 'The project owners add them.' },
})

export const ZeroResults = meta.story({
  args: {
    title: 'No matches',
    children: 'Nothing matches “sales”.',
    action: (
      <Button type="button" variant="quiet">
        Clear filter
      </Button>
    ),
  },
})
