import preview from '#.storybook/preview'
import { useState } from 'react'
import { Button } from './Button'
import { Dialog, DialogActions, DialogClose, DialogContent } from './Dialog'
import { Field, FieldDescription, FieldInput, FieldLabel } from './Field'

function CreateCatalog({ initiallyOpen }: { initiallyOpen: boolean }) {
  const [open, setOpen] = useState(initiallyOpen)
  const [name, setName] = useState('finance')
  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <Button type="button" onClick={() => setOpen(true)}>
        Create catalog
      </Button>
      <DialogContent
        title="Create catalog"
        description="A catalog holds namespaces, tables and volumes."
      >
        <form
          className="flex flex-col gap-4 [&>*]:m-0 [&>*]:max-w-none"
          onSubmit={(event) => {
            event.preventDefault()
            setOpen(false)
          }}
        >
          <Field>
            <FieldLabel>Name</FieldLabel>
            <FieldInput value={name} onChange={(event) => setName(event.target.value)} />
            <FieldDescription>
              Tables are named <code>{name || 'catalog'}.&lt;namespace&gt;.&lt;table&gt;</code>.
            </FieldDescription>
          </Field>
          <Field>
            <FieldLabel className="flex-row gap-1">
              Description <span className="font-normal text-muted">(optional)</span>
            </FieldLabel>
            <FieldInput render={<textarea rows={3} placeholder="What the catalog is for" />} />
          </Field>
          <DialogActions>
            <DialogClose render={<Button type="button" variant="quiet" />}>Cancel</DialogClose>
            <Button type="submit">Create catalog</Button>
          </DialogActions>
        </form>
      </DialogContent>
    </Dialog>
  )
}

const meta = preview.meta({
  render: () => <CreateCatalog initiallyOpen={false} />,
})

export const Closed = meta.story()

/** A small create form: a title, one sentence, the fields, then Cancel and "Create catalog". */
export const Open = meta.story({ render: () => <CreateCatalog initiallyOpen /> })
