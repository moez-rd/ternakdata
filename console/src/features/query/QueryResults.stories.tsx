import preview from '#.storybook/preview'
import { QueryResults } from './QueryResults'

const result = {
  columns: [
    { name: 'status', type: 'string' },
    { name: 'orders', type: 'bigint' },
    { name: 'revenue', type: 'decimal(12,2)' },
    { name: 'note', type: 'string' },
  ],
  rows: [
    ['cancelled', 18, '1204.50', null],
    ['delivered', 1342, '98120.75', 'includes "gift" orders, wrapped'],
    ['pending', 97, '6310.00', null],
    ['shipped', 405, '30552.10', null],
  ],
  truncated: false,
}

const meta = preview.meta({
  component: QueryResults,
  decorators: [
    (Story) => (
      <div className="h-80 border border-border">
        <Story />
      </div>
    ),
  ],
  args: { run: { status: 'succeeded', result, durationMs: 1840 } },
})

export const Succeeded = meta.story()

export const Truncated = meta.story({
  args: { run: { status: 'succeeded', result: { ...result, truncated: true }, durationMs: 2310 } },
})

export const NoRows = meta.story({
  args: { run: { status: 'succeeded', result: { ...result, rows: [] }, durationMs: 420 } },
})

export const Running = meta.story({ args: { run: { status: 'running' } } })

export const Failed = meta.story({
  args: {
    run: {
      status: 'failed',
      error: new Error('[TABLE_OR_VIEW_NOT_FOUND] The table or view `lab`.`shop_raw`.`order` cannot be found.'),
      durationMs: 610,
    },
  },
})

export const Idle = meta.story({ args: { run: { status: 'idle' } } })
