import preview from '#.storybook/preview'
import { withRouter } from '#.storybook/router'
import { Breadcrumb } from './Breadcrumb'

const PARAMS = { project: 'sales-analytics' }

const meta = preview.meta({
  component: Breadcrumb,
  decorators: [withRouter('/p/sales-analytics/ingestions/shop_orders')],
  args: {
    items: [
      { label: 'sales-analytics', to: '/p/$project', params: PARAMS },
      { label: 'Ingestions', to: '/p/$project/ingestions', params: PARAMS },
      { label: 'shop_orders' },
    ],
  },
})

/** The last item is the current page, not a link. */
export const Page = meta.story()

/** A file's or catalog object's path, in the code font, under its own name. */
export const Path = meta.story({
  args: {
    label: 'File path',
    mono: true,
    items: [
      { label: 'Shared', to: '/p/$project/workspaces', params: PARAMS },
      { label: 'etl', to: '/p/$project/workspaces', params: PARAMS },
      { label: 'daily_orders.sql' },
    ],
  },
})
