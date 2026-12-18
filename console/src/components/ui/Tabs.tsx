import { Tabs as BaseTabs } from '@base-ui/react/tabs'
import { Link, useMatchRoute, type LinkProps } from '@tanstack/react-router'
import type { ReactNode } from 'react'
import { cn } from '@/lib/cn'

export interface TabLink {
  label: string
  to: NonNullable<LinkProps['to']>
  params?: Record<string, string>
  /** A number beside the label, such as how many runs there are. */
  count?: number
}

/**
 * A detail page's tabs, a Base UI tab list whose tabs are links: each tab is a route, so it
 * survives a reload and can be linked. The current route's tab is selected; `children` is
 * its panel, usually the route's `<Outlet />`.
 */
export function Tabs({
  label,
  tabs,
  className,
  children,
}: {
  /** The tab list's name, usually the object's kind: "Ingestion". */
  label: string
  tabs: TabLink[]
  className?: string
  children?: ReactNode
}) {
  const matchRoute = useMatchRoute()
  const matches = (tab: TabLink, fuzzy: boolean) =>
    matchRoute({ to: tab.to, params: tab.params as never, fuzzy }) !== false
  // The tab of this exact route; else the deepest tab above it, as for a run under Runs.
  const exact = tabs.findIndex((tab) => matches(tab, false))
  const selected =
    exact !== -1
      ? exact
      : tabs.reduce(
          (best, tab, index) =>
            matches(tab, true) && (best === -1 || tab.to.length > tabs[best].to.length) ? index : best,
          -1,
        )

  return (
    <BaseTabs.Root value={selected} className={className}>
      <BaseTabs.List aria-label={label} className="relative flex gap-6 overflow-x-auto">
        {tabs.map((tab, index) => (
          <BaseTabs.Tab
            key={tab.label}
            value={index}
            nativeButton={false}
            render={<Link to={tab.to} params={tab.params as never} />}
            className={cn(
              'flex shrink-0 items-center gap-1.5 border-b-3 border-transparent pt-2 pb-2.5 font-medium whitespace-nowrap text-muted no-underline outline-none hover:text-text hover:no-underline',
              'focus-visible:rounded-sm focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-accent',
              'data-[active]:border-accent data-[active]:font-semibold data-[active]:text-text',
            )}
          >
            {tab.label}
            {tab.count !== undefined && (
              <span className="rounded-sm bg-neutral-bg px-1.5 text-xs font-medium text-neutral">
                {tab.count}
              </span>
            )}
          </BaseTabs.Tab>
        ))}
      </BaseTabs.List>
      {children !== undefined && (
        <BaseTabs.Panel value={selected} className="outline-none">
          {children}
        </BaseTabs.Panel>
      )}
    </BaseTabs.Root>
  )
}
