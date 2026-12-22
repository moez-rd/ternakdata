import preview from '#.storybook/preview'
import { withRouter } from '#.storybook/router'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { useState, type ComponentType } from 'react'
import type { Protocol } from '@/api/client'
import { Button } from '@/components/ui/Button'
import { protocolsQuery } from '@/features/sharing/api'
import { CreateCollectionDialog } from './CreateCollectionDialog'

const PROJECT = 'sales-analytics'

const PROTOCOLS: Protocol[] = [
  {
    kind: 'http',
    title: 'HTTP',
    description: 'Call query endpoints with GET requests returning JSON or CSV.',
    objects: ['query_endpoint'],
  },
]

function withProtocols(Story: ComponentType) {
  const [client] = useState(() => {
    const queryClient = new QueryClient()
    queryClient.setQueryData(protocolsQuery.queryKey, PROTOCOLS)
    return queryClient
  })
  return (
    <QueryClientProvider client={client}>
      <Story />
    </QueryClientProvider>
  )
}

function Demo({ initiallyOpen }: { initiallyOpen: boolean }) {
  const [open, setOpen] = useState(initiallyOpen)
  return (
    <>
      <Button type="button" onClick={() => setOpen(true)}>
        Create collection
      </Button>
      <CreateCollectionDialog project={PROJECT} open={open} onOpenChange={setOpen} />
    </>
  )
}

const meta = preview.meta({
  title: 'Features/Sharing/Create collection dialog',
  decorators: [withProtocols, withRouter(`/p/${PROJECT}/sharing/collections`)],
  render: () => <Demo initiallyOpen={false} />,
})

export const Closed = meta.story()

export const Open = meta.story({ render: () => <Demo initiallyOpen /> })
