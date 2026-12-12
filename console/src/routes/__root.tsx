import type { QueryClient } from '@tanstack/react-query'
import { createRootRouteWithContext, Link, Outlet, useMatch } from '@tanstack/react-router'
import { Sidebar } from '@/components/Sidebar'
import { Card } from '@/components/ui/Card'
import { ToastProvider } from '@/components/ui/Toast'

export interface RouterContext {
  queryClient: QueryClient
}

export const Route = createRootRouteWithContext<RouterContext>()({
  component: RootLayout,
  notFoundComponent: NotFound,
})

function RootLayout() {
  // The sign-in page stands alone: the sidebar asks the API who is signed in.
  const signingIn = useMatch({ from: '/login', shouldThrow: false })
  if (signingIn) {
    return <Outlet />
  }
  return (
    <ToastProvider>
      <div className="grid min-h-screen grid-cols-[15rem_minmax(0,1fr)] max-md:block">
        <Sidebar />
        <main className="mx-auto w-full max-w-[960px] px-6 py-8">
          <Outlet />
        </main>
      </div>
    </ToastProvider>
  )
}

function NotFound() {
  return (
    <Card>
      <h2>Page not found</h2>
      <Link to="/projects">Back to projects</Link>
    </Card>
  )
}
