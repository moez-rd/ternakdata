import { toast } from '@/lib/toast'

/** Puts a file's or folder's logical path on the clipboard, or shows it when the browser
 * refuses (no permission, or a page that is not secure). */
export function copyPath(path: string) {
  void navigator.clipboard
    .writeText(path)
    .then(() => toast.add({ title: 'Path copied to clipboard.' }))
    .catch(() => toast.add({ title: 'Could not copy the path. Copy it from here:', description: path }))
}
