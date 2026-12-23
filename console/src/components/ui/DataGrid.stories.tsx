import preview from '#.storybook/preview'
import { DataGrid, type DataColumn } from './DataGrid'

const ORDER_COLUMNS: DataColumn[] = [
  { name: 'order_id', type: 'bigint' },
  { name: 'status', type: 'string' },
  { name: 'amount', type: 'decimal(12,2)' },
  { name: 'weight_kg', type: 'double' },
  { name: 'paid', type: 'boolean' },
  { name: 'ordered_at', type: 'timestamp' },
  { name: 'items', type: 'array<string>' },
]

/** Orders that look real and come out the same every time. */
function orders(count: number): unknown[][] {
  let seed = 7
  const random = () => (seed = (seed * 16807) % 2147483647) / 2147483647
  const pick = <T,>(values: T[]) => values[Math.floor(random() * values.length)]!
  return Array.from({ length: count }, (_, index) => {
    const status = pick(['delivered', 'delivered', 'delivered', 'shipped', 'pending', 'cancelled'])
    const day = String(1 + Math.floor((index * 20) / count)).padStart(2, '0')
    const hour = String(7 + Math.floor(random() * 11)).padStart(2, '0')
    return [
      1001 + index,
      status,
      status === 'cancelled' ? null : (20 + random() * 380).toFixed(2),
      Math.round(random() * 480) / 10,
      random() < 0.08 ? null : status === 'delivered' || random() < 0.5,
      `2026-12-${day}T${hour}:00:00`,
      [pick(['feed', 'salt', 'hay']), pick(['rope', 'bell', 'gate'])],
    ]
  })
}

const meta = preview.meta({
  component: DataGrid,
  decorators: [
    (Story) => (
      <div className="flex h-[32rem] flex-col border border-border">
        <Story />
      </div>
    ),
  ],
  args: { columns: ORDER_COLUMNS, rows: orders(40), label: 'Query results', className: 'min-h-0 flex-1' },
})

/** Statistics open, as at first. */
export const Open = meta.story({ args: { initiallyFolded: false } })

/** Folded to one thin row. The choice holds for every grid in the browser. */
export const Folded = meta.story({ args: { initiallyFolded: true } })

export const NoRows = meta.story({ args: { rows: [], initiallyFolded: false } })

/** Long text is cut in the cell; hover shows it whole. */
export const Truncated = meta.story({
  args: {
    initiallyFolded: false,
    columns: [
      { name: 'tag', type: 'string' },
      { name: 'note', type: 'string' },
      { name: 'payload', type: 'struct<source:string,lines:array<string>>' },
    ],
    rows: [
      [
        'A-101',
        'Moved to the north pen after the morning check because the water line there was repaired',
        { source: 'scale', lines: ['38.6 kg at 07:10', 'checked by the night shift', 'no fever'] },
      ],
      ['A-102', 'Fine', { source: 'manual', lines: [] }],
    ],
  },
})

/**
 * Only nulls, NaN and infinity, one value, every value distinct, an empty string, and two
 * columns with the same name: each still has its own statistics, and none fails.
 */
export const SpecialCases = meta.story({
  args: {
    initiallyFolded: false,
    columns: [
      { name: 'tag', type: 'string' },
      { name: 'reading', type: 'double' },
      { name: 'reading', type: 'double' },
      { name: 'pen', type: 'string' },
      { name: 'checked_on', type: 'date' },
      { name: 'deleted_at', type: 'timestamp' },
      { name: 'flag', type: 'boolean' },
      { name: 'note', type: 'string' },
    ],
    rows: [
      ['A-101', 38.6, 'nan', 'north', '2026-12-01', null, null, 'Fine'],
      ['A-102', 'nan', 'inf', 'north', '2026-12-01', null, null, null],
      ['A-103', 39.1, '-inf', 'north', '2026-12-01', null, null, ''],
      ['A-104', null, 'nan', 'north', '2026-12-01', null, null, ''],
    ],
  },
})

/** Ten thousand rows: folding and scrolling do not work the statistics out again. */
export const ManyRows = meta.story({ args: { rows: orders(10_000), initiallyFolded: false } })
