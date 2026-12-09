import type { QueryClient } from '@tanstack/react-query'
import { createRootRouteWithContext, Link, Outlet } from '@tanstack/react-router'
import { Sidebar } from '../components/Sidebar'

export interface RouterContext {
  queryClient: QueryClient
}

export const Route = createRootRouteWithContext<RouterContext>()({
  component: RootLayout,
  notFoundComponent: NotFound,
})

function RootLayout() {
  return (
    <div className="shell">
      <Sidebar />
      <main className="page">
        <Outlet />
      </main>
    </div>
  )
}

function NotFound() {
  return (
    <section className="card">
      <h2>Page not found</h2>
      <Link to="/projects">Back to projects</Link>
    </section>
  )
}
