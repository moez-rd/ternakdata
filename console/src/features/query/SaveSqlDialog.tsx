import { useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { meQuery } from '@/api/me'
import { DialogForm } from '@/components/DialogForm'
import { Dialog, DialogContent } from '@/components/ui/Dialog'
import { useCreateFile, workspacesQuery } from '@/features/workspaces/api'
import { mineLabel } from '@/features/workspaces/workspacePaths'
import { Field } from '@/components/ui/Field'
import { Input } from '@/components/ui/Input'

/** Where a saved query went: a path in the caller's built-in private workspace. */
export interface SavedTo {
  /** The workspace's id. */
  workspace: string
  path: string
}

/** The file's path: the folder without its outer slashes, then the name with ".sql" added. */
function filePath(folder: string, name: string): string {
  const file = name.trim().toLowerCase().endsWith('.sql') ? name.trim() : `${name.trim()}.sql`
  const dir = folder.trim().replace(/^\/+|\/+$/g, '')
  return dir ? `${dir}/${file}` : file
}

/**
 * Saves the SQL as a new file in the caller's built-in private workspace, which every member
 * of the project has. Folders are made as needed; a file already at the path is refused, not replaced.
 */
export function SaveSqlDialog({
  project,
  sql,
  open,
  onOpenChange,
  onSaved,
}: {
  project: string
  sql: string
  open: boolean
  onOpenChange: (open: boolean) => void
  onSaved: (saved: SavedTo) => void
}) {
  const { data: workspaces } = useQuery(workspacesQuery(project))
  const { data: me } = useQuery(meQuery())
  const privateLabel = mineLabel(me)
  const mine = workspaces?.find((workspace) => workspace.private && workspace.builtin)
  const create = useCreateFile({ project, id: mine?.id ?? '' })
  const [name, setName] = useState('')
  const [folder, setFolder] = useState('')

  function onChange(next: boolean) {
    onOpenChange(next)
    if (!next) {
      setName('')
      setFolder('')
      create.reset()
    }
  }

  const path = filePath(folder, name || 'query')
  return (
    <Dialog open={open} onOpenChange={onChange}>
      <DialogContent title="Save to workspace" description={`A copy of this SQL as a file in ${privateLabel}, your private workspace.`}>
        <DialogForm
          submit="Save"
          pending="Saving…"
          error={create.error}
          isPending={create.isPending}
          disabled={!mine}
          onSubmit={() =>
            mine &&
            create.mutate(
              { path, content: sql },
              {
                onSuccess: () => {
                  onChange(false)
                  onSaved({ workspace: mine.id, path })
                },
              },
            )
          }
        >
          <Field label="Name" hint=".sql is added when left out.">
            <Input
              required
              placeholder="daily_orders"
              value={name}
              onChange={(event) => setName(event.target.value)}
            />
          </Field>
          <Field
            label="Folder"
            hint={
              <>
                Empty for the top of {privateLabel}; a new folder is made. Saved as <code>{path}</code>.
              </>
            }
          >
            <Input
              placeholder="reports"
              value={folder}
              onChange={(event) => setFolder(event.target.value)}
            />
          </Field>
        </DialogForm>
      </DialogContent>
    </Dialog>
  )
}
