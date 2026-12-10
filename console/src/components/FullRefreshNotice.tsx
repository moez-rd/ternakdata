import type { ReactNode } from 'react'
import { Icon } from './Icon'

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
    <div className="notice">
      <Icon name="warning" />
      <div className="notice-content">
        {children}
        <div className="actions">
          <button type="button" disabled={disabled} onClick={onStart}>
            <Icon name="refresh" />
            Start full refresh
          </button>
          <button type="button" className="button-quiet" onClick={onCancel}>
            Cancel
          </button>
        </div>
      </div>
    </div>
  )
}
