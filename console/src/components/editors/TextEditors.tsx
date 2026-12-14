import { CodeMirror } from '@/components/editors/CodeMirror'
import type { EditorProps } from '@/components/editors/types'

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
