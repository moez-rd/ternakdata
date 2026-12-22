import { useSuspenseQuery } from '@tanstack/react-query'
import { Link } from '@tanstack/react-router'
import { useState } from 'react'
import type { Collection } from '@/api/client'
import { DialogForm } from '@/components/DialogForm'
import { Checkbox } from '@/components/ui/Checkbox'
import { Dialog, DialogContent } from '@/components/ui/Dialog'
import { Fieldset } from '@/components/ui/Field'
import { endpointsQuery, useAddToCollection } from '@/features/sharing/api'

/** Puts query endpoints of the project in a collection: those it does not hold yet. */
export function AddEndpointsDialog({
  project,
  collection,
  open,
  onOpenChange,
}: {
  project: string
  collection: Collection
  open: boolean
  onOpenChange: (open: boolean) => void
}) {
  const { data: endpoints } = useSuspenseQuery(endpointsQuery(project))
  const add = useAddToCollection(project, collection.id)
  const [picked, setPicked] = useState<string[]>([])
  const others = endpoints.filter((e) => !e.collections.some((c) => c.id === collection.id))

  function handleOpenChange(next: boolean) {
    onOpenChange(next)
    if (!next) {
      setPicked([])
      add.reset()
    }
  }

  return (
    <Dialog open={open} onOpenChange={handleOpenChange}>
      <DialogContent
        title="Add endpoints"
        description={`The consumers of ${collection.display_name} can call them once they are added.`}
      >
        <DialogForm
          submit="Add endpoints"
          pending="Adding…"
          error={add.error}
          isPending={add.isPending}
          disabled={picked.length === 0}
          onSubmit={() => add.mutate(picked, { onSuccess: () => handleOpenChange(false) })}
        >
          {others.length === 0 ? (
            <p className="inline-links text-muted">
              {endpoints.length === 0
                ? 'The project has no query endpoints yet. '
                : 'The collection already holds every query endpoint of the project. '}
              <Link to="/p/$project/sharing/endpoints/new" params={{ project }}>
                Create one
              </Link>
              , then add it here.
            </p>
          ) : (
            <Fieldset legend="Query endpoints" className="max-h-[50vh] gap-3 overflow-y-auto">
              {others.map((endpoint) => (
                <div key={endpoint.id}>
                  <Checkbox
                    checked={picked.includes(endpoint.id)}
                    onCheckedChange={(checked) =>
                      setPicked(
                        checked
                          ? [...picked, endpoint.id]
                          : picked.filter((id) => id !== endpoint.id),
                      )
                    }
                  >
                    {endpoint.display_name}
                  </Checkbox>
                  {endpoint.description && (
                    <p className="m-0 text-sm text-muted">{endpoint.description}</p>
                  )}
                </div>
              ))}
            </Fieldset>
          )}
        </DialogForm>
      </DialogContent>
    </Dialog>
  )
}
