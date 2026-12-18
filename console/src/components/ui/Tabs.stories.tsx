import preview from '#.storybook/preview'
import { withRouter } from '#.storybook/router'
import { Tabs, type TabLink } from './Tabs'

const PARAMS = { project: 'sales-analytics', ingestion: 'shop_orders' }

// The Runs and Settings routes come with the pipeline pages (TD-38).
const TABS: TabLink[] = [
  { label: 'Overview', to: '/p/$project/ingestions/$ingestion', params: PARAMS },
  { label: 'Runs', to: '/p/$project/ingestions/$ingestion/runs' as TabLink['to'], params: PARAMS, count: 24 },
  { label: 'Settings', to: '/p/$project/ingestions/$ingestion/settings' as TabLink['to'], params: PARAMS },
]

const meta = preview.meta({
  component: Tabs,
  decorators: [withRouter('/p/sales-analytics/ingestions/shop_orders')],
  args: { label: 'Ingestion', tabs: TABS, children: <p>The Overview tab's content.</p> },
})

/** The route picks the tab. Arrow keys move between tabs; Enter follows the link. */
export const Overview = meta.story()

/** A route under a tab, such as one run, keeps its tab selected. */
export const UnderATab = meta.story({
  decorators: [withRouter('/p/sales-analytics/ingestions/shop_orders/runs/7f3a21c')],
  args: { children: <p>A run, under the Runs tab.</p> },
})
