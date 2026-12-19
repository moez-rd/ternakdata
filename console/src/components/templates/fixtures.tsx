// Example content shared by the template stories.
import { Icon } from '@/components/Icon'
import { Button } from '@/components/ui/Button'
import { EditorPage, type SaveState } from './EditorPage'

export const SQL = `-- Daily revenue per order status, for the finance dashboard.
with orders as (
  select order_id, status, total, date(created_at) as day
  from main.raw.shop.orders
  where created_at >= current_date() - interval 90 days
)
select
  day,
  status,
  count(*) as orders,
  sum(total) as revenue
from orders
where status <> 'cancelled'
group by day, status
order by day desc;`

const PARAMS = { project: 'sales-analytics' }

/** Stands in for CodeMirror: line numbers and the text. */
export function FakeEditor({ text }: { text: string }) {
  const lines = text.split('\n')
  return (
    <div className="flex min-h-full bg-code-bg font-mono text-code leading-[22px]">
      <div aria-hidden="true" className="border-r border-border/60 bg-code-bg py-3 pr-3 pl-4 text-right text-muted select-none">
        {lines.map((_, index) => (
          <div key={index}>{index + 1}</div>
        ))}
      </div>
      <pre className="m-0 flex-1 px-4 py-3 font-[inherit] whitespace-pre text-text">{text}</pre>
    </div>
  )
}

export function DailyOrders({ saveState }: { saveState: SaveState }) {
  return (
    <EditorPage
      path={[
        { label: 'Shared', to: '/p/$project/workspace', params: PARAMS },
        { label: 'etl', to: '/p/$project/workspace', params: PARAMS },
        { label: 'daily_orders.sql' },
      ]}
      saveState={saveState}
      actions={
        <Button type="button" disabled={saveState !== 'unsaved'}>
          <Icon name="save" />
          Save
        </Button>
      }
      status="SQL · edited by Budi Santoso 2 minutes ago"
      statusEnd="Line 14, column 26"
    >
      <FakeEditor text={SQL} />
    </EditorPage>
  )
}
