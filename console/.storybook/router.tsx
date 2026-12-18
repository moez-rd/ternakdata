import {
  createMemoryHistory,
  createRootRoute,
  createRouter,
  RouterProvider,
} from '@tanstack/react-router'
import { useState, type ComponentType } from 'react'

/**
 * A decorator for stories with router links: a router that knows only the address the story
 * starts on, so links render and the current page is marked, without the console's routes.
 */
export function withRouter(path: string) {
  return function RouterDecorator(Story: ComponentType) {
    const [router] = useState(() =>
      createRouter({
        routeTree: createRootRoute({ component: () => <Story /> }),
        history: createMemoryHistory({ initialEntries: [path] }),
      }),
    )
    return <RouterProvider router={router} />
  }
}
