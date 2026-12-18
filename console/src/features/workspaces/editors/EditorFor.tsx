import { NotebookEditor } from '@/features/workspaces/editors/NotebookEditor'
import { CodeEditor, PlainEditor } from '@/features/workspaces/editors/TextEditors'
import type { EditorProps } from '@/features/workspaces/editors/types'

/**
 * The editor of the kind the file type names. The control plane picks the kind, never the
 * extension here: a new file type of a known kind needs nothing in the console.
 */
export function EditorFor(props: EditorProps) {
  switch (props.fileType.editor) {
    case 'code':
      return <CodeEditor {...props} />
    case 'notebook':
      return <NotebookEditor {...props} />
    // Markdown gets its own editor and preview later. A kind this console does not know yet
    // is text too.
    default:
      return <PlainEditor {...props} />
  }
}
