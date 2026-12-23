import { useEffect, useState } from 'react'
import preview from '#.storybook/preview'
import { createToasts, type ToastMessage } from '@/lib/toast'
import { Button } from './Button'
import { ToastProvider } from './Toast'

const DONE: ToastMessage = { title: 'Deleted connection sales.' }

const UNDER_WAY: ToastMessage = {
  type: 'info',
  title: (
    <>
      Started <a href="#run">run 42</a> of daily_orders, version 3.
    </>
  ),
}

const FAILED: ToastMessage = {
  type: 'error',
  title: 'Could not copy the path. Copy it from here:',
  description:
    '/Volumes/warehouse/landing/exports/orders_2026_12_23_full_reload_of_every_region_and_currency.parquet',
}

/** Shows one toast of each type at once, and more on a click. */
function Toasts() {
  const [toasts] = useState(createToasts)

  useEffect(() => {
    const shown = [FAILED, UNDER_WAY, DONE].map(toasts.add)
    return () => shown.forEach((id) => toasts.manager.close(id))
  }, [toasts])

  return (
    <ToastProvider toasts={toasts}>
      <div className="flex gap-2">
        <Button variant="quiet" onClick={() => toasts.add(DONE)}>
          Done
        </Button>
        <Button variant="quiet" onClick={() => toasts.add(UNDER_WAY)}>
          Under way
        </Button>
        <Button variant="quiet" onClick={() => toasts.add(FAILED)}>
          Failed
        </Button>
      </div>
    </ToastProvider>
  )
}

const meta = preview.meta({
  component: Toasts,
  // In a frame of its own on the docs page, because toasts float in the corner of the screen.
  parameters: { docs: { story: { inline: false, height: '26rem' } } },
})

export const Types = meta.story()
