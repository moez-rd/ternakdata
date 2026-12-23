import { useSuspenseQuery } from '@tanstack/react-query'
import { createFileRoute, Outlet, useNavigate } from '@tanstack/react-router'
import { useState } from 'react'
import { Icon } from '@/components/Icon'
import { StatusBadge } from '@/components/StatusBadge'
import { DetailPage } from '@/components/templates/DetailPage'
import { MenuItem } from '@/components/ui/Menu'
import { catalogQuery, useDeleteCatalog } from '@/features/catalogs/api'
import { CreateNamespaceDialog } from '@/features/catalogs/dialogs'
import { breadcrumb } from '@/features/catalogs/paths'
import { useCanManageProject } from '@/features/projects/api'

// A catalog: its Overview and, for owners, its Settings, each tab a route.
export const Route = createFileRoute('/p/$project/catalog/$catalog/_tabs')({
  component: CatalogPage,
})

function CatalogPage() {
  const { project, catalog: name } = Route.useParams()
  const { data: catalog } = useSuspenseQuery(catalogQuery(project, name))
  const navigate = useNavigate()
  const canManage = useCanManageProject(project)
  const remove = useDeleteCatalog(project, name)
  const [creating, setCreating] = useState(false)
  const params = { project, catalog: name }

  return (
    <DetailPage
      kind="Catalog"
      breadcrumb={breadcrumb(project, [name])}
      title={catalog.display_name}
      badge={<StatusBadge status={catalog.status} />}
      summary={catalog.description || undefined}
      menu={
        catalog.may_write &&
        catalog.status === 'active' && (
          <MenuItem onClick={() => setCreating(true)}>
            <Icon name="plus" />
            Create namespace
          </MenuItem>
        )
      }
      remove={
        canManage
          ? {
              noun: 'catalog',
              name,
              remove,
              onDeleted: () => void navigate({ to: '/p/$project/catalog', params: { project } }),
              children: (
                <p>
                  This deletes the catalog on the catalog server (Lakekeeper) and its bucket, with
                  every file in it, its volumes' too. It cannot be undone. The catalog server
                  refuses while the catalog still holds namespaces or tables.
                </p>
              ),
            }
          : undefined
      }
      tabs={[
        { label: 'Overview', to: '/p/$project/catalog/$catalog', params },
        ...(canManage ? [{ label: 'Settings', to: '/p/$project/catalog/$catalog/settings' as const, params }] : []),
      ]}
    >
      <Outlet />
      <CreateNamespaceDialog project={project} catalog={name} open={creating} onOpenChange={setCreating} />
    </DetailPage>
  )
}
