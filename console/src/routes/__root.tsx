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
  const editor = useMatches({ select: (matches) => matches.some((match) => match.staticData.editor) })
  const template = useMatches({
    select: (matches) => matches.some((match) => match.staticData.template),
  })
  if (signingIn || consenting) {
    return <Outlet />
  }
  return (
    <ToastProvider>
      <div className="min-h-screen md:flex">
        <Sidebar />
        <main
          className={cn(
            'w-full min-w-0 md:flex-1',
            !template && 'mx-auto px-6 py-8',
            !template && (editor ? 'max-w-none' : 'max-w-[960px]'),
          )}
        >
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
