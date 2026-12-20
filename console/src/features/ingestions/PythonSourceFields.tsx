import { Link } from '@tanstack/react-router'
import type { Connection } from '@/api/client'
import { Select } from '@/components/ui/Select'
import { workspaceFileLink } from '@/features/workspaces/workspacePaths'
import { MainFilePicker } from '@/features/workspaces/MainFilePicker'
import { NO_CONNECTION, pythonMainPath, type PythonSource } from './pythonSource'

/**
 * What a Python ingestion runs: a file of a folder of the shared workspace, picked on a
 * tree, the function in it that gives a dlt source, and the connection whose settings and
 * secret the function gets, of any kind, or none.
 */
export function PythonSourceFields({
  project,
  source,
  onChange,
  connections,
  connection,
  onConnectionChange,
}: {
  project: string
  source: PythonSource
  onChange: (source: PythonSource) => void
  connections: Connection[]
  /** A connection's slug, or empty for none. */
  connection: string
  onConnectionChange: (slug: string) => void
}) {
  return (
    <>
      <label>
        Folder
        <input
          maxLength={900}
          placeholder="Optional, such as ingest/shop"
          value={source.folder}
          onChange={(event) => onChange({ ...source, folder: event.target.value })}
        />
        <small className="text-muted">
          The folder of the shared workspace that is published, with its requirements.txt.
        </small>
      </label>
      <MainFilePicker
        project={project}
        accepts={(path) => path.endsWith('.py')}
        hint="The .py file that defines the source."
        folder={source.folder}
        value={source.main}
        onChange={(main) => onChange({ ...source, main })}
      />
      <label>
        Function
        <input
          required
          maxLength={63}
          pattern="[A-Za-z_][A-Za-z0-9_]*"
          value={source.function}
          onChange={(event) => onChange({ ...source, function: event.target.value })}
        />
        <small className="text-muted">
          Gives a <code>@dlt.source</code>, a <code>@dlt.resource</code> or a list of resources.
          It gets <code>settings</code> and <code>secret</code> if it takes them.
        </small>
      </label>
      <label>
        Connection
        <Select
          value={connection}
          onValueChange={onConnectionChange}
          options={[
            { value: NO_CONNECTION, label: 'None' },
            ...connections.map((c) => ({
              value: c.slug,
              label: `${c.display_name} (${c.slug})`,
            })),
          ]}
        />
        <small className="text-muted">
          Optional. Its settings (a custom connection's values by name) and its secret go to
          the function; the secret never reaches the log.
        </small>
      </label>
    </>
  )
}

/** A Python source, as the `dt` and `dd` pairs of a Details list. */
export function PythonSourceDetails({
  project,
  source,
}: {
  project: string
  source: PythonSource
}) {
  const path = pythonMainPath(source)
  return (
    <>
      <dt>Code</dt>
      <dd>
        <Link {...workspaceFileLink(project, 'shared', path)}>
          <code className="wrap-anywhere">{path}</code>
        </Link>
      </dd>
      <dt>Function</dt>
      <dd>
        <code>{source.function}</code>
      </dd>
    </>
  )
}
