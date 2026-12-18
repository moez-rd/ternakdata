import { createFileRoute, notFound, Outlet } from '@tanstack/react-router'
import { ApiError } from '@/api/client'
import { EmptyState } from '@/components/ui/EmptyState'
import { catalogQuery } from '@/features/catalogs/api'

export const Route = createFileRoute('/p/$project/catalog/$catalog')({
  loader: async ({ context, params }) => {
    try {
      await context.queryClient.ensureQueryData(catalogQuery(params.project, params.catalog))
    } catch (error) {
      if (error instanceof ApiError && error.status === 404) {
        throw notFound()
      }
      throw error
    }
  },
  notFoundComponent: CatalogNotFound,
  component: Outlet,
})

function CatalogNotFound() {
  const { catalog } = Route.useParams()
  return (
    <EmptyState title="Catalog not found" className="m-8">
      There is no catalog <code>{catalog}</code> in this project.
    </EmptyState>
  )
}
