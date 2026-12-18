import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { createRouter, RouterProvider } from '@tanstack/react-router'
import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import { RouteError } from '@/components/RouteError'
import '@/index.css'
import { routeTree } from '@/routeTree.gen'

const queryClient = new QueryClient({
  defaultOptions: { queries: { staleTime: 10_000 } },
})

const router = createRouter({
  routeTree,
  // Vite's `base` ("/console/"), so the router and the asset URLs share one prefix.
  basepath: import.meta.env.BASE_URL,
  context: { queryClient },
  defaultPreload: 'intent',
  // React Query owns caching, so the router always calls loaders and lets it decide.
  defaultPreloadStaleTime: 0,
  defaultErrorComponent: RouteError,
  scrollRestoration: true,
})

declare module '@tanstack/react-router' {
  interface Register {
    router: typeof router
  }
  interface StaticDataRouteOption {
    /** An editor page: it takes the whole width, and the sidebar starts collapsed. */
    editor?: boolean
    /**
     * The page is built on a template (src/components/templates), which sets its own width and
     * padding. Goes away once every page is (TD-41).
     */
    template?: boolean
  }
}

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <QueryClientProvider client={queryClient}>
      <RouterProvider router={router} />
    </QueryClientProvider>
  </StrictMode>,
)
