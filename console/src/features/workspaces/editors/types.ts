import type { FileType } from '@/api/client'

export type CursorPosition = {
  line: number
  column: number
  cell?: number
}

/** What every editor of a workspace file is given. */
export type EditorProps = {
  /** The content it opens with. It owns the text from then on: a new `key` starts it over. */
  initial: string
  fileType: FileType
  /** The file's path, which names the editor for assistive technology. */
  label: string
  onChange: (content: string) => void
  onCursorChange?: (cursor: CursorPosition) => void
}
