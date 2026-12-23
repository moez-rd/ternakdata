import { Icon } from '@/components/Icon'
import { missingPlace, useNameTargetState, type NameTargetState } from '@/features/workspaces/editors/nameTarget'
import { cn } from '@/lib/cn'

/** The line below the catalog beside an editor: where a name goes, or where one just went. */
export function NameTargetLine() {
  return <NameTargetText state={useNameTargetState()} />
}

export function NameTargetText({ state }: { state: NameTargetState }) {
  const { place, message } = state
  const inserted = message?.inserted === true
  const text = inserted
    ? message.text
    : place
      ? `Inserts into ${place.editor}, ${place.line === null ? 'at the end' : `line ${place.line}`}`
      : missingPlace(state)
  return (
    <div className="shrink-0 border-t border-border py-2 pr-3 pl-4 text-sm text-muted">
      <p className="m-0 flex items-center gap-2">
        <Icon name={inserted ? 'check' : 'insert'} className={cn('shrink-0', (inserted || place) && 'text-accent')} />
        <span title={text} className="min-w-0 truncate">
          {text}
        </span>
      </p>
      {/* Says what happened, and not each move of the cursor. */}
      <p role="status" className="sr-only">
        {message && <span key={message.id}>{message.text}</span>}
      </p>
    </div>
  )
}
