import { isolateHistory } from '@codemirror/commands'
import type { Text } from '@codemirror/state'
import type { EditorView } from '@codemirror/view'
import { createContext, useContext, useSyncExternalStore } from 'react'
import { insertedText, shortName, type CatalogName } from './insertName'

/** Where a name would go. */
export interface NamePlace {
  /** The editor, as the reader knows it: "Cell 2", "load_targets.py". */
  editor: string
  /** Null in an editor not used yet, which takes the name at its end. */
  line: number | null
}

export interface NameTargetState {
  place: NamePlace | null
  /** Whether a notebook is open: without a `place`, one of its cells has to be used first. */
  notebook: boolean
  /** What just happened, for a few seconds. */
  message: { text: string; inserted: boolean; /** Tells two of the same apart. */ id: number } | null
}

interface Editor {
  view: EditorView
  name: string
  language: string | null | undefined
  /** Whether someone has been in it: only then does its cursor say where a name goes. */
  used: boolean
}

const MESSAGE_MS = 3000

/** What to do before a name can go anywhere. */
export const missingPlace = ({ notebook }: Pick<NameTargetState, 'notebook'>) =>
  notebook ? 'Click in a cell to insert names' : 'Open a file to insert names'

/**
 * Where the catalog beside an editor puts its names: the editor last used, at its cursor.
 * Editors sign in and out as they open and close, so a name never goes to one that is gone.
 */
export function createNameTarget() {
  const listeners = new Set<() => void>()
  const editors = new Map<EditorView, Editor>()
  let current: Editor | null = null
  let notebooks = 0
  let panelFocused = false
  let state: NameTargetState = { place: null, notebook: false, message: null }
  let timer: ReturnType<typeof setTimeout> | undefined
  let count = 0
  // The last insert, for the next one to continue its list.
  let last: { view: EditorView; kind: CatalogName['kind']; doc: Text; at: number } | null = null

  function placeOf(editor: Editor | null): NamePlace | null {
    if (!editor) {
      return null
    }
    const { doc, selection } = editor.view.state
    return { editor: editor.name, line: editor.used ? doc.lineAt(selection.main.from).number : null }
  }

  function update(message = state.message) {
    for (const editor of editors.values()) {
      // CodeMirror.tsx draws the cursor of the editor that has this, also without the focus.
      editor.view.dom.toggleAttribute('data-name-target', panelFocused && editor === current && editor.used)
    }
    const place = placeOf(current)
    const notebook = notebooks > 0
    const samePlace = place?.editor === state.place?.editor && place?.line === state.place?.line
    if (samePlace && notebook === state.notebook && message === state.message) {
      return
    }
    state = { place: samePlace ? state.place : place, notebook, message }
    listeners.forEach((listener) => listener())
  }

  function say(text: string, inserted: boolean) {
    clearTimeout(timer)
    timer = setTimeout(() => update(null), MESSAGE_MS)
    count += 1
    update({ text, inserted, id: count })
  }

  return {
    subscribe(listener: () => void) {
      listeners.add(listener)
      return () => void listeners.delete(listener)
    },
    getSnapshot: () => state,

    /** Signs an editor in. `whole` is one that is all there is to write in, such as a file's: it
     * takes names before it is used. */
    add(view: EditorView, { whole, ...editor }: { name: string; language: Editor['language']; whole: boolean }) {
      const added = { view, used: false, ...editor }
      editors.set(view, added)
      if (whole) {
        current = added
      }
      update()
      return () => {
        editors.delete(view)
        if (current === added) {
          current = null
          last = null
          update(null)
        }
      }
    },
    rename(view: EditorView, name: string) {
      const editor = editors.get(view)
      if (editor) {
        editor.name = name
        update()
      }
    },
    /** The editor has the focus, or its cursor was moved. */
    use(view: EditorView) {
      const editor = editors.get(view)
      if (editor) {
        editor.used = true
        current = editor
        update()
      }
    },
    /** The editor's text changed, and with it maybe the cursor's line. */
    changed(view: EditorView) {
      if (current?.view === view) {
        update()
      }
    },
    addNotebook() {
      notebooks += 1
      update()
      return () => {
        notebooks -= 1
        update()
      }
    },
    setPanelFocused(focused: boolean) {
      panelFocused = focused
      update()
    },

    /** The editor that takes names, to give it the focus. */
    element: () => current?.view.contentDOM ?? null,

    /** Puts a name in, or says why it cannot. */
    insert(name: CatalogName, { focus }: { focus: boolean }) {
      if (!current) {
        say(missingPlace(state), false)
        return
      }
      const editor = current
      const { view } = editor
      const before = view.state
      const end = before.doc.length
      const { from, to } = editor.used ? before.selection.main : { from: end, to: end }
      const follows =
        last !== null &&
        last.view === view &&
        last.kind === name.kind &&
        last.doc === before.doc &&
        last.at === from &&
        from === to
      const { insert, cursor } = insertedText(before, { from, to }, name, { language: editor.language, follows })
      editor.used = true
      view.dispatch({
        changes: { from, to, insert },
        selection: { anchor: cursor },
        // One undo takes back this insert and nothing else.
        annotations: isolateHistory.of('full'),
        userEvent: 'input',
        scrollIntoView: true,
      })
      last = { view, kind: name.kind, doc: view.state.doc, at: cursor }
      if (focus) {
        view.focus()
      }
      say(`Added ${shortName(name)} to ${editor.name}`, true)
    },
  }
}

export type NameTarget = ReturnType<typeof createNameTarget>

/** The page's, for the editors and the catalog panel in it. A page without a panel has none. */
export const NameTargetContext = createContext<NameTarget | null>(null)

export function useNameTarget(): NameTarget {
  const target = useContext(NameTargetContext)
  if (!target) {
    throw new Error('useNameTarget must be used inside a NameTargetContext')
  }
  return target
}

export function useNameTargetState(): NameTargetState {
  const target = useNameTarget()
  return useSyncExternalStore(target.subscribe, target.getSnapshot)
}
