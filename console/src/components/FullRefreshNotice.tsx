import type { ReactNode } from 'react'
import { Button } from './Button'
import { Icon } from './Icon'
import { Notice } from './Notice'

/** Asks before a full refresh: it starts over what earlier runs built. */
export function FullRefreshNotice({
  children,
  disabled,
  onStart,
  onCancel,
}: {
  children: ReactNode
  disabled: boolean
  onStart: () => void
  onCancel: () => void
}) {
  return (
    <Notice icon="warning">
      {children}
      <div className="mt-2 flex items-center gap-4">
        <Button type="button" disabled={disabled} onClick={onStart}>
          <Icon name="refresh" />
          Start full refresh
        </Button>
        <Button type="button" variant="quiet" onClick={onCancel}>
          Cancel
        </Button>
      </div>
    </Notice>
  )
}
