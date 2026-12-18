import { CodeMirror } from '@/features/workspaces/editors/CodeMirror'
import type { EditorProps } from '@/features/workspaces/editors/types'

/** Code, highlighted by the file type's language. */
export function CodeEditor({ initial, fileType, label, onChange }: EditorProps) {
  return (
    <CodeMirror fill initial={initial} language={fileType.language} label={label} onChange={onChange} />
  )
}

/** Text without highlighting. */
export function PlainEditor({ initial, label, onChange }: EditorProps) {
  return <CodeMirror fill initial={initial} language={null} label={label} onChange={onChange} />
}
