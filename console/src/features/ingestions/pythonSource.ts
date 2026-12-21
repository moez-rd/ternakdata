import type { PythonIngestionSource } from '@/api/client'
import { mainFilePath } from '@/features/versions/publishedTarget'

/** A Python source as the forms edit it: without its kind. */
export type PythonSource = Omit<PythonIngestionSource, 'kind'>

/** "No connection", in the connection select: no connection slug is empty. */
export const NO_CONNECTION = ''

/** A new Python source: function source(), in a file still to pick. */
export function newPythonSource(): PythonSource {
  return { folder: '', main: '', function: 'source' }
}

/** The workspace path of a Python source's main file. */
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
