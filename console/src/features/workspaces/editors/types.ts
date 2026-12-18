import type { FileType } from '@/api/client'

/** What every editor of a workspace file is given. */
export type EditorProps = {
  /** The content it opens with. It owns the text from then on: a new `key` starts it over. */
  initial: string
  fileType: FileType
  /** The file's path, which names the editor for assistive technology. */
  label: string
  onChange: (content: string) => void
}
