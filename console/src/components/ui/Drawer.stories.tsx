import preview from '#.storybook/preview'
import { useState } from 'react'
import { Button } from './Button'
import { Drawer } from './Drawer'

function Example({ initiallyOpen }: { initiallyOpen: boolean }) {
  const [open, setOpen] = useState(initiallyOpen)
  return (
    <>
      <Button type="button" variant="quiet" onClick={() => setOpen(true)}>
        Open drawer
      </Button>
      <Drawer open={open} onOpenChange={setOpen} title="Navigation">
        <div className="flex flex-col gap-3 p-4">
          <p className="m-0">Escape, the backdrop or a swipe to the left closes it.</p>
          <Button type="button" variant="quiet" onClick={() => setOpen(false)}>
            Close
          </Button>
        </div>
      </Drawer>
    </>
  )
}

const meta = preview.meta({
  render: () => <Example initiallyOpen={false} />,
})

export const Closed = meta.story()

export const Open = meta.story({ render: () => <Example initiallyOpen /> })
