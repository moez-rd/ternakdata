import { useQuery, type QueryClient } from '@tanstack/react-query'
import { createRootRouteWithContext, Link, Outlet } from '@tanstack/react-router'
import { meQuery } from '../api/me'

export interface RouterContext {
  queryClient: QueryClient
}

export const Route = createRootRouteWithContext<RouterContext>()({
  component: RootLayout,
  notFoundComponent: NotFound,
})

function RootLayout() {
  return (
    <>
      <header className="topbar">
        <Link to="/projects" className="brand">
          Ternak Data
        </Link>
        <UserMenu />
      </header>
      <main className="page">
        <Outlet />
      </main>
    </>
  )
}

function UserMenu() {
  const { data: me } = useQuery(meQuery())
  if (!me?.auth_enabled) {
    return null
  }
  return (
    <div className="user-menu">
      <Link to="/shared">Shared with me</Link>
      {me.is_platform_admin && <Link to="/users">Users</Link>}
      <span title={me.email ?? undefined}>{me.display_name}</span>
      {/* A form post, not fetch: the control plane answers with a redirect to the IdP. */}
      <form method="post" action="/auth/logout">
        <button type="submit" className="button-quiet">
          Log out
        </button>
      </form>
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
