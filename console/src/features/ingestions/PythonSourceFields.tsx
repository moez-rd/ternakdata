import { Field } from '@/components/ui/Field'
import { Input } from '@/components/ui/Input'
import { MainFilePicker } from '@/features/workspaces/MainFilePicker'
import type { PythonSource } from './pythonSource'

/**
 * What a Python ingestion runs: a file of a folder of the shared workspace, picked on a
 * tree, and the function in it that gives a dlt source.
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
      <Field
        label="Folder"
        optional
        hint="The folder of the shared workspace that is published, with its requirements.txt."
      >
        <Input
          maxLength={900}
          placeholder="ingest/shop"
          value={source.folder}
          onChange={(event) => onChange({ ...source, folder: event.target.value })}
        />
      </Field>
      <MainFilePicker
        project={project}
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
