import type { QueryClient } from '@tanstack/react-query'
import {
  createRootRouteWithContext,
  Link,
  Outlet,
  useMatch,
  useMatches,
} from '@tanstack/react-router'
import { Sidebar } from '@/components/Sidebar'
import { Card } from '@/components/ui/Card'
import { ToastProvider } from '@/components/ui/Toast'
import { cn } from '@/lib/cn'

export interface RouterContext {
  queryClient: QueryClient
}

export const Route = createRootRouteWithContext<RouterContext>()({
  component: RootLayout,
  notFoundComponent: NotFound,
})

function RootLayout() {
  // Sign-in pages stand alone: the sidebar asks the API who is signed in, and an agent's
  // consent page shows nothing but the question.
  const signingIn = useMatch({ from: '/login', shouldThrow: false })
  const consenting = useMatch({ from: '/authorize', shouldThrow: false })
  const wide = useMatches({ select: (matches) => matches.some((match) => match.staticData.wide) })
  if (signingIn || consenting) {
    return <Outlet />
  }
  return (
    <ToastProvider>
      <div className="grid min-h-screen grid-cols-[15rem_minmax(0,1fr)] max-md:block">
        <Sidebar />
        <main className={cn('mx-auto w-full px-6 py-8', wide ? 'max-w-none' : 'max-w-[960px]')}>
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
