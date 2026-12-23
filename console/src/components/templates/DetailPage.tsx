import { Link, type LinkProps } from '@tanstack/react-router'
import { useState, type ReactNode } from 'react'
import { DeleteDialog, type DeleteProps } from '@/components/DeleteForm'
import { Icon } from '@/components/Icon'
import { TemplateHeader } from '@/components/templates/TemplateHeader'
import type { BreadcrumbItem } from '@/components/ui/Breadcrumb'
import { Button } from '@/components/ui/Button'
import { Menu, MenuContent, MenuItem, MenuSeparator, MenuTrigger } from '@/components/ui/Menu'
import { Tabs, type TabLink } from '@/components/ui/Tabs'
import { Tooltip } from '@/components/ui/Tooltip'
import { cn } from '@/lib/cn'
import { buttonStyles } from '@/lib/styles'

/**
 * The Detail template: one object. A header (breadcrumb, title and status badge,
 * the primary action, Edit, a ⋯ menu that ends in Delete), the object's tabs below it, each a
 * route, and the selected tab's content. On the Overview tab, `aside` is a bar on the right
 * with the object's status and what is known about it, in `AsideSection`s.
 */
export function DetailPage({
  breadcrumb,
  title,
  badge,
  summary,
  edit,
  action,
  menu,
  remove,
  kind,
  tabs,
  banner,
  aside,
  children,
}: {
  breadcrumb: BreadcrumbItem[]
  title: string
  /** The object's status, a `StatusBadge`. */
  badge?: ReactNode
  /** The object's own data under the title, such as what an ingestion copies. */
  summary?: ReactNode
  /** Its edit page, or what opens its edit dialog, for those who may change it. */
  edit?: { to: LinkProps['to']; params: Record<string, string> } | (() => void)
  /** The primary action, such as Run. */
  action?: ReactNode
  /** More actions, as `MenuItem`s, above Delete in the ⋯ menu. */
  menu?: ReactNode
  /** Delete, last in the ⋯ menu, confirmed in an `AlertDialog`. */
  remove?: DeleteProps
  /** What the object is, the tab list's name: "Ingestion". */
  kind: string
  /** None for an object with one view, such as a namespace's contents. */
  tabs?: TabLink[]
  /** Messages about the object, such as "Settings saved.", before all else on every tab. */
  banner?: ReactNode
  /** Beside the Overview tab's content; above it on a narrow screen. */
  aside?: ReactNode
  /** The selected tab's content, usually the route's `<Outlet />`. */
  children: ReactNode
}) {
  const [deleting, setDeleting] = useState(false)
  const editLabel = `Edit ${kind.toLowerCase()}`

  return (
    <div className="flex min-h-[calc(100dvh-var(--mobile-bar))] flex-col md:min-h-dvh">
      <header className="flex flex-col gap-3 border-b border-border bg-bg px-8 pt-6 max-md:px-4">
        <TemplateHeader
          breadcrumb={breadcrumb}
          title={title}
          badge={badge}
          summary={summary}
          actions={
            (edit || action || menu || remove) && (
              <>
                {action}
                {edit && (
                  <Tooltip label={editLabel}>
                    {typeof edit === 'function' ? (
                      <Button
                        type="button"
                        variant="quiet"
                        iconOnly
                        aria-label={editLabel}
                        onClick={edit}
                      >
                        <Icon name="rename" />
                      </Button>
                    ) : (
                      <Link
                        to={edit.to}
                        params={edit.params as never}
                        aria-label={editLabel}
                        className={buttonStyles('quiet', undefined, { iconOnly: true })}
                      >
                        <Icon name="rename" />
                      </Link>
                    )}
                  </Tooltip>
                )}
                {(menu || remove) && (
                  <Menu>
                    <MenuTrigger
                      render={
                        <Button type="button" variant="quiet" iconOnly aria-label="More actions" />
                      }
                    >
                      <Icon name="more" />
                    </MenuTrigger>
                    <MenuContent align="end" className="min-w-48">
                      {menu}
                      {menu && remove && <MenuSeparator />}
                      {remove && (
                        <MenuItem
                          className="text-danger data-[highlighted]:text-danger"
                          onClick={() => setDeleting(true)}
                        >
                          <Icon name="delete" />
                          Delete {remove.noun}
                        </MenuItem>
                      )}
                    </MenuContent>
                  </Menu>
                )}
              </>
            )
          }
        />
        {tabs ? <Tabs label={kind} tabs={tabs} /> : <div className="pb-3" />}
      </header>
      <div
        className={cn(
          'flex flex-1 flex-col',
          aside &&
            'min-[1100px]:grid min-[1100px]:grid-cols-[minmax(0,1fr)_280px] min-[1100px]:grid-rows-[auto_1fr]',
        )}
      >
        <div className="flex min-w-0 flex-col gap-4 px-8 pt-6 empty:hidden max-md:px-4 min-[1100px]:col-start-1">
          {banner}
        </div>
        {aside && (
          <aside
            aria-label="Status and about"
            className="flex flex-col gap-6 border-border px-8 py-6 max-[1099px]:border-b max-md:px-4 min-[1100px]:col-start-2 min-[1100px]:row-span-2 min-[1100px]:row-start-1 min-[1100px]:border-l min-[1100px]:px-6"
          >
            {aside}
          </aside>
        )}
        <div className="flex min-w-0 flex-1 flex-col gap-4 px-8 pt-6 pb-12 max-md:px-4 min-[1100px]:col-start-1 min-[1100px]:row-start-2">
          {children}
        </div>
      </div>
      {remove && <DeleteDialog {...remove} open={deleting} onOpenChange={setDeleting} />}
    </div>
  )
}

/** A group of values in the `aside` of a `DetailPage`: "Status", "About". */
export function AsideSection({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="flex flex-col gap-4 not-first:border-t not-first:border-border not-first:pt-6">
      <h2 className="m-0">{title}</h2>
      {children}
    </section>
  )
}
