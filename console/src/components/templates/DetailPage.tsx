import { useState, type ReactNode } from 'react'
import { DeleteDialog, type DeleteProps } from '@/components/DeleteForm'
import { Icon } from '@/components/Icon'
import { TemplateHeader } from '@/components/templates/TemplateHeader'
import type { BreadcrumbItem } from '@/components/ui/Breadcrumb'
import { Button } from '@/components/ui/Button'
import { Menu, MenuContent, MenuItem, MenuSeparator, MenuTrigger } from '@/components/ui/Menu'
import { Tabs, type TabLink } from '@/components/ui/Tabs'

/**
 * The Detail template: one object. A header (breadcrumb, title and status badge,
 * the primary action, a ⋯ menu that ends in Delete), the object's tabs below it, each a route,
 * and the selected tab's content. Editing lives in a Settings tab.
 */
export function DetailPage({
  breadcrumb,
  title,
  badge,
  summary,
  action,
  menu,
  remove,
  kind,
  tabs,
  children,
}: {
  breadcrumb: BreadcrumbItem[]
  title: string
  /** The object's status, a `StatusBadge`. */
  badge?: ReactNode
  /** The object's own data under the title, such as what an ingestion copies. */
  summary?: ReactNode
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
  /** The selected tab's content, usually the route's `<Outlet />`. */
  children: ReactNode
}) {
  const [deleting, setDeleting] = useState(false)

  return (
    <div className="flex flex-col">
      <header className="flex flex-col gap-3 border-b border-border bg-bg px-8 pt-6 max-md:px-4">
        <TemplateHeader
          breadcrumb={breadcrumb}
          title={title}
          badge={badge}
          summary={summary}
          actions={
            (action || menu || remove) && (
              <>
                {action}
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
      <div className="flex flex-col gap-4 px-8 pt-6 pb-12 max-md:px-4">{children}</div>
      {remove && <DeleteDialog {...remove} open={deleting} onOpenChange={setDeleting} />}
    </div>
  )
}
