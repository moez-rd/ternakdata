import type { PythonIngestionSource } from '@/api/client'
import { mainFilePath } from '../versions/publishedTarget'

/** A Python source as the forms edit it: without its kind. */
export type PythonSource = Omit<PythonIngestionSource, 'kind'>

/** "No connection", in the connection select: no connection id is empty. */
export const NO_CONNECTION = ''

/** A new Python source: function source(), in a file of `workspace` still to pick. */
export function newPythonSource(workspace: string): PythonSource {
  return { workspace_id: workspace, folder: '', main: '', function: 'source' }
}

/** The path of a Python source's main file in its workspace. */
export function pythonMainPath(source: PythonSource): string {
  return mainFilePath(source.folder, source.main)
}

/** Why the Python source cannot be saved yet, or null. The API checks this and more. */
export function pythonSourceProblem(source: PythonSource): string | null {
  if (!source.main.endsWith('.py')) {
    return 'pick the .py file that defines the source'
  }
  if (!/^[A-Za-z_][A-Za-z0-9_]*$/.test(source.function)) {
    return 'name the function that gives the source'
  }
  return null
}
