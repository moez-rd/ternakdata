import { createFileRoute, notFound, Outlet } from '@tanstack/react-router'
import { ApiError } from '@/api/client'
import { EmptyState } from '@/components/ui/EmptyState'
import { protocolsQuery, shareQuery } from '@/features/sharing/api'

// A share: its details, plus endpoints under it and its own tabbed layout (_tabs.tsx).
export const Route = createFileRoute('/p/$project/sharing/$share')({
  staticData: { template: true },
  loader: async ({ context, params }) => {
    try {
      await Promise.all([
        context.queryClient.ensureQueryData(shareQuery(params.project, params.share)),
        context.queryClient.ensureQueryData(protocolsQuery),
      ])
    } catch (error) {
      if (error instanceof ApiError && error.status === 404) {
        throw notFound()
      }
      throw error
    }
  },
  notFoundComponent: ShareNotFound,
  component: ShareLayout,
})

function ShareLayout() {
  return <Outlet />
}

function ShareNotFound() {
  const { share: slug } = Route.useParams()
  return (
    <>
      <h1 className="sr-only">Share</h1>
      <EmptyState title="Share not found" className="m-8">
        There is no share with the slug <code>{slug}</code> in this project.
      </EmptyState>
    </>
  )
}
