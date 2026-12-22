import { useNavigate } from '@tanstack/react-router'
import { useState } from 'react'
import type { ProtocolKind } from '@/api/client'
import { DialogForm } from '@/components/DialogForm'
import { Dialog, DialogContent } from '@/components/ui/Dialog'
import { useCreateCollection } from '@/features/sharing/api'
import { ProtocolsField } from '@/features/sharing/ProtocolsField'
import { Field } from '@/components/ui/Field'
import { Input, Textarea } from '@/components/ui/Input'

/** Creates a collection in a dialog; larger edits live on the collection's Settings tab. */
export function CreateCollectionDialog({
  project,
  open,
  onOpenChange,
}: {
  project: string
  open: boolean
  onOpenChange: (open: boolean) => void
}) {
  const navigate = useNavigate()
  const create = useCreateCollection(project)
  const [displayName, setDisplayName] = useState('')
  const [description, setDescription] = useState('')
  const [protocols, setProtocols] = useState<ProtocolKind[]>(['http'])

  function handleOpenChange(next: boolean) {
    onOpenChange(next)
    if (!next) {
      setDisplayName('')
      setDescription('')
      setProtocols(['http'])
      create.reset()
    }
  }

  return (
    <Dialog open={open} onOpenChange={handleOpenChange}>
      <DialogContent
        title="Create collection"
        description="A collection gives query endpoints of the project to the consumers you choose."
      >
        <DialogForm
          submit="Create collection"
          pending="Creating…"
          error={create.error}
          isPending={create.isPending}
          onSubmit={() =>
            create.mutate(
              { display_name: displayName, description, protocols },
              {
                onSuccess: (collection) => {
                  handleOpenChange(false)
                  void navigate({
                    to: '/p/$project/sharing/collections/$collection',
                    params: { project, collection: collection.id },
                    search: { created: true },
                  })
                },
              },
            )
          }
        >
          <Field label="Display name">
            <Input
              required
              maxLength={100}
              value={displayName}
              onChange={(event) => setDisplayName(event.target.value)}
            />
          </Field>
          <Field label="Description" optional>
            <Textarea
              rows={2}
              maxLength={2000}
              value={description}
              onChange={(event) => setDescription(event.target.value)}
            />
          </Field>
          <ProtocolsField value={protocols} onChange={setProtocols} />
        </DialogForm>
      </DialogContent>
    </Dialog>
  )
}
