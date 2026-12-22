import { createFileRoute, redirect } from '@tanstack/react-router'

// Data sharing opens on its first list.
export const Route = createFileRoute('/p/$project/sharing/')({
  beforeLoad: ({ params }) => {
    throw redirect({ to: '/p/$project/sharing/endpoints', params, replace: true })
  },
})
