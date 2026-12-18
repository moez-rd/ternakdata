import preview from '#.storybook/preview'
import { withRouter } from '#.storybook/router'
import { DailyOrders } from './fixtures'

const meta = preview.meta({
  decorators: [withRouter('/p/sales-analytics/workspaces')],
  parameters: { layout: 'fullscreen' },
  // The template fills its parent; here a box of the height an explorer would give it.
  render: () => (
    <div className="h-[36rem]">
      <DailyOrders saveState="unsaved" />
    </div>
  ),
})

/** A changed file: Save is on, and the toolbar says so. */
export const Unsaved = meta.story()

export const Saved = meta.story({
  render: () => (
    <div className="h-[36rem]">
      <DailyOrders saveState="saved" />
    </div>
  ),
})
