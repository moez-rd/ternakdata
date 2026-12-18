import { toast } from '@/lib/toast'

/**
 * Puts a path or name on the clipboard, or shows it when the browser refuses (no permission, or
 * a page that is not secure). `what` names it in the message: "Name copied to clipboard."
 */
export function copyPath(path: string, what = 'Path') {
  void navigator.clipboard
    .writeText(path)
    .then(() => toast.add({ title: `${what} copied to clipboard.` }))
    .catch(() => toast.add({ title: `Could not copy the ${what.toLowerCase()}. Copy it from here:`, description: path }))
}
