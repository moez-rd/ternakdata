import { useQuery } from '@tanstack/react-query'
import type { VersionChanges } from '@/api/client'
import { DialogForm } from '@/components/DialogForm'
import { ErrorMessage } from '@/components/ErrorMessage'
import { Dialog, DialogContent } from '@/components/ui/Dialog'
import { changesQuery, usePublish, type VersionOwner } from '@/features/versions/api'
import { hasVersionChanges } from '@/features/versions/publishedTarget'
import { toast } from '@/lib/toast'

/**
 * Publishes a target's workspace folder as its next version, after showing the paths added,
 * changed and removed since the latest one.
 */
export function PublishDialog({
  owner,
  label,
  hasOpenEdits = true,
  open,
  onOpenChange,
}: {
  owner: VersionOwner
  /** The target's display name. */
  label: string
  /** Whether a file of it may be open somewhere with edits not saved. */
  hasOpenEdits?: boolean
  open: boolean
  onOpenChange: (open: boolean) => void
}) {
  const changes = useQuery({ ...changesQuery(owner), enabled: open })
  const publish = usePublish(owner)
  const nothing = changes.data !== undefined && !hasVersionChanges(changes.data)

  return (
    <Dialog
      open={open}
      onOpenChange={(next) => {
        onOpenChange(next)
        if (!next) {
          publish.reset()
        }
      }}
    >
      <DialogContent
        title={`Publish ${label}`}
        description={`Runs run the new version from now on, once the packages of its requirements.txt are installed. It takes the saved files${hasOpenEdits ? ': save open edits first' : ''}.`}
      >
        <DialogForm
          submit="Publish"
          pending="Publishing…"
          error={publish.error}
          isPending={publish.isPending}
          disabled={!changes.data || nothing}
          onSubmit={() =>
            publish.mutate(undefined, {
              onSuccess: (version) => {
                onOpenChange(false)
                toast.add({ title: `Published version ${version.number} of ${label}.` })
              },
            })
          }
        >
          {changes.isPending ? (
            <p className="text-muted">Comparing with the latest version…</p>
          ) : changes.error ? (
            <ErrorMessage error={changes.error} />
          ) : (
            <ChangeList changes={changes.data} />
          )}
        </DialogForm>
      </DialogContent>
    </Dialog>
  )
}

const GROUPS = [
  { key: 'added', label: 'Added', tone: 'text-ok', sign: '+' },
  { key: 'changed', label: 'Changed', tone: 'text-warn', sign: '~' },
  { key: 'removed', label: 'Removed', tone: 'text-danger', sign: '−' },
] as const

function ChangeList({ changes }: { changes: VersionChanges }) {
  if (!hasVersionChanges(changes)) {
    return <p>Nothing changed since version {changes.version}.</p>
  }
  return (
    <div className="flex flex-col gap-3">
      <p>
        {changes.version === null
          ? 'The first version holds these files:'
          : `Changes since version ${changes.version}:`}
      </p>
      {changes.location_changed && (
        <p className="text-muted">
          The workspace, folder or main file is not the one of the latest version.
        </p>
      )}
      {changes.environment_failed && (
        <p className="text-muted">
          The packages of version {changes.version} could not be installed: publishing installs
          them again.
        </p>
      )}
      {GROUPS.map(
        ({ key, label, tone, sign }) =>
          changes[key].length > 0 && (
            <section key={key} aria-label={label}>
              <h3 className="m-0 mb-1 text-sm font-semibold">
                {label} <span className="font-normal text-muted">({changes[key].length})</span>
              </h3>
              <ul className="m-0 max-h-40 list-none overflow-y-auto p-0 font-mono text-sm">
                {changes[key].map((path) => (
                  <li key={path} className="flex gap-2">
                    <span aria-hidden className={tone}>
                      {sign}
                    </span>
                    {path}
                  </li>
                ))}
              </ul>
            </section>
          ),
      )}
    </div>
  )
}
