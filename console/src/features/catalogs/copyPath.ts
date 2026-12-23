import { toast } from '@/lib/toast'

/**
 * Puts a path or name on the clipboard, or shows it when the browser refuses (no permission, or
 * a page that is not secure). `what` names it in the message: "Name copied to clipboard."
 */
export async function copyPath(path: string, what = 'Path') {
  try {
    // A page that is not secure has no `navigator.clipboard`, so this throws there too.
    await navigator.clipboard.writeText(path)
    toast.add({ title: `${what} copied to clipboard.` })
  } catch {
    toast.add({
      type: 'error',
      title: `Could not copy the ${what.toLowerCase()}. Copy it from here:`,
      description: path,
    })
  }
}
