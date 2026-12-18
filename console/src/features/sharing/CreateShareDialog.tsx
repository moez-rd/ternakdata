import { useNavigate } from '@tanstack/react-router'
import { useState } from 'react'
import type { ProtocolKind } from '@/api/client'
import { DialogForm } from '@/components/DialogForm'
import { Dialog, DialogContent } from '@/components/ui/Dialog'
import { Field, FieldDescription, FieldInput, FieldLabel } from '@/components/ui/Field'
import { useCreateShare } from '@/features/sharing/api'
import { ProtocolsField } from '@/features/sharing/ProtocolsField'
import { SLUG_PATTERN, slugify } from '@/lib/slug'

/** Creates a share in a dialog; larger edits live on the share's Settings tab. */
export function CreateShareDialog({
  project,
  open,
  onOpenChange,
}: {
  project: string
  open: boolean
  onOpenChange: (open: boolean) => void
}) {
  const navigate = useNavigate()
  const create = useCreateShare(project)
  const [displayName, setDisplayName] = useState('')
  // null until the user edits the slug; until then it follows the display name.
  const [editedSlug, setEditedSlug] = useState<string | null>(null)
  const [description, setDescription] = useState('')
  const [protocols, setProtocols] = useState<ProtocolKind[]>(['http'])
  const slug = editedSlug ?? slugify(displayName)

  function handleOpenChange(next: boolean) {
    onOpenChange(next)
    if (!next) {
      setDisplayName('')
      setEditedSlug(null)
      setDescription('')
      setProtocols(['http'])
      create.reset()
    }
  }

  return (
    <Dialog open={open} onOpenChange={handleOpenChange}>
      <DialogContent
        title="Create share"
        description="A share holds query endpoints and the consumers allowed to read them."
      >
        <DialogForm
          submit="Create share"
          pending="Creating…"
          error={create.error}
          isPending={create.isPending}
          onSubmit={() =>
            create.mutate(
              { slug, display_name: displayName, description, protocols },
              {
                onSuccess: (share) => {
                  handleOpenChange(false)
                  void navigate({
                    to: '/p/$project/sharing/$share',
                    params: { project, share: share.slug },
                    search: { created: true },
                  })
                },
              },
            )
          }
        >
          <Field>
            <FieldLabel>Display name</FieldLabel>
            <FieldInput
              required
              maxLength={100}
              value={displayName}
              onChange={(event) => setDisplayName(event.target.value)}
            />
          </Field>
          <Field>
            <FieldLabel>Slug</FieldLabel>
            <FieldInput
              required
              pattern={SLUG_PATTERN}
              value={slug}
              onChange={(event) => setEditedSlug(event.target.value)}
            />
            <FieldDescription>
              Part of its endpoints&apos; URLs: 3 to 40 lowercase letters, digits or hyphens. It
              cannot be changed later.
            </FieldDescription>
          </Field>
          <Field>
            <FieldLabel className="flex-row gap-1">
              Description <span className="font-normal text-muted">(optional)</span>
            </FieldLabel>
            <FieldInput
              render={<textarea rows={2} maxLength={2000} />}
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
