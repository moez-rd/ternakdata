import { Field } from '@/components/ui/Field'
import { Input } from '@/components/ui/Input'
import { MainFilePicker } from '@/features/workspaces/MainFilePicker'
import { SharedWorkspaceField } from '@/features/workspaces/SharedWorkspaceField'
import type { PythonSource } from './pythonSource'

/**
 * What a Python ingestion runs: a file of a folder of a shared workspace, picked on a tree,
 * and the function in it that gives a dlt source.
 */
export function PythonSourceFields({
  project,
  source,
  onChange,
}: {
  project: string
  source: PythonSource
  onChange: (source: PythonSource) => void
}) {
  return (
    <>
      <SharedWorkspaceField
        project={project}
        value={source.workspace_id}
        // Another workspace has other files.
        onChange={(workspace_id) => onChange({ ...source, workspace_id, folder: '', main: '' })}
      />
      <Field
        label="Folder"
        optional
        hint="The folder of the workspace that is published, with its requirements.txt."
      >
        <Input
          maxLength={900}
          placeholder="ingest/shop"
          value={source.folder}
          onChange={(event) => onChange({ ...source, folder: event.target.value })}
        />
      </Field>
      <MainFilePicker
        key={source.workspace_id}
        project={project}
        workspace={source.workspace_id}
        accepts={(path) => path.endsWith('.py')}
        hint="The .py file that defines the source."
        folder={source.folder}
        value={source.main}
        onChange={(main) => onChange({ ...source, main })}
      />
      <Field
        label="Function"
        hint={
          <>
            Gives a <code>@dlt.source</code>, a <code>@dlt.resource</code> or a list of resources.
            It gets <code>settings</code> and <code>secret</code> if it takes them.
          </>
        }
      >
        <Input
          required
          maxLength={63}
          pattern="[A-Za-z_][A-Za-z0-9_]*"
          value={source.function}
          onChange={(event) => onChange({ ...source, function: event.target.value })}
        />
      </Field>
    </>
  )
}
