import { syntaxHighlighting } from '@codemirror/language'
import { Compartment, EditorState, Prec } from '@codemirror/state'
import { keymap } from '@codemirror/view'
import { indentWithTab } from '@codemirror/commands'
import { basicSetup, EditorView } from 'codemirror'
import { useContext, useEffect, useLayoutEffect, useRef, useState } from 'react'
import { NameTargetContext } from '@/features/workspaces/editors/nameTarget'
import { cn } from '@/lib/cn'
import { highlightStyle, LANGUAGES } from '@/lib/highlight'

// The console's colors, so the editor follows its light and dark themes.
const theme = EditorView.theme({
  '&': {
    color: 'var(--text)',
    backgroundColor: 'var(--code-bg)',
    border: '1px solid var(--border-field)',
    borderRadius: '6px',
    fontSize: '0.875rem',
  },
  '&.cm-focused': { outline: '3px solid var(--accent)', outlineOffset: '-1px' },
  '.cm-scroller': { fontFamily: 'var(--font-mono)' },
  '.cm-content': { caretColor: 'var(--text)' },
  '.cm-cursor, .cm-dropCursor': { borderLeftColor: 'var(--text)' },
  // While the focus is in the catalog panel: where its names go (nameTarget.ts).
  '&[data-name-target]:not(.cm-focused) > .cm-scroller > .cm-cursorLayer .cm-cursor': {
    display: 'block',
    borderLeft: '2px solid var(--accent)',
  },
  '.cm-gutters': {
    color: 'var(--muted)',
    backgroundColor: 'var(--code-bg)',
    borderRight: '1px solid var(--border)',
    borderRadius: '6px 0 0 6px',
  },
  '.cm-activeLine': { backgroundColor: 'color-mix(in srgb, var(--accent) 6%, transparent)' },
  '.cm-activeLineGutter': {
    color: 'var(--text)',
    backgroundColor: 'color-mix(in srgb, var(--accent) 10%, transparent)',
  },
  '&.cm-focused > .cm-scroller > .cm-selectionLayer .cm-selectionBackground, .cm-selectionBackground, .cm-content ::selection':
    { backgroundColor: 'color-mix(in srgb, var(--accent) 28%, transparent)' },
  '.cm-matchingBracket, &.cm-focused .cm-matchingBracket': {
    backgroundColor: 'color-mix(in srgb, var(--accent) 20%, transparent)',
    outline: '1px solid var(--border-field)',
  },
  '.cm-panels, .cm-tooltip': {
    color: 'var(--text)',
    backgroundColor: 'var(--surface)',
    border: '1px solid var(--border)',
  },
  '.cm-tooltip-autocomplete > ul > li[aria-selected]': {
    color: 'var(--accent-text)',
    backgroundColor: 'var(--accent)',
  },
  '.cm-foldPlaceholder': { color: 'var(--muted)', backgroundColor: 'var(--code-bg)', border: 'none' },
})

const bareTheme = EditorView.theme({
  '&': { border: 'none', borderRadius: '0' },
  '&.cm-focused': { outline: 'none' },
  '.cm-gutters': { borderRadius: '0' },
})

// The same measures as the code of a run's output (features/runs/NotebookView.tsx).
const cellTheme = EditorView.theme({
  '.cm-scroller': { lineHeight: '1.25rem' },
  '.cm-content': { padding: '0.6875rem 0' },
  '.cm-line': { padding: '0 1rem 0 0' },
  '.cm-gutters': { borderRight: 'none' },
  '.cm-lineNumbers .cm-gutterElement': { minWidth: '2.125rem', padding: '0 0.625rem 0 0', fontSize: '0.75rem' },
  // Every cell has an active line of its own, also the cells without the focus.
  '.cm-activeLine, .cm-activeLineGutter': { backgroundColor: 'transparent' },
  '.cm-activeLineGutter': { color: 'inherit' },
})

// The tab index says that the focus can enter, which scrolls long lines into view.
const contentAttributes = (label: string) =>
  EditorView.contentAttributes.of({ 'aria-label': label, tabindex: '0' })

/**
 * A CodeMirror editor. It starts from `initial` and owns its text from then on, telling
 * `onChange` of each edit; give it a new `key` to start it over. Tab indents: Esc, then
 * Tab, leaves it. With `onRun`, Ctrl+Enter (Cmd+Enter on a Mac) calls it. It takes names from
 * the catalog panel of its page, if there is one.
 */
export function CodeMirror({
  initial,
  language,
  label,
  name,
  onChange,
  onRun,
  onEscape,
  onBlur,
  onCursorChange,
  fill = false,
  bare = false,
  cell = false,
  autoFocus = false,
  className,
}: {
  initial: string
  language: string | null | undefined
  /** The accessible name of the text area. */
  label: string
  /** What the catalog panel calls it: "Cell 2". */
  name: string
  onChange: (content: string) => void
  onRun?: () => void
  onEscape?: () => void
  /** The focus left it, `to` another element or none. */
  onBlur?: (to: Element | null) => void
  onCursorChange?: (cursor: { line: number; column: number }) => void
  /** Fill the height of its container and scroll inside, rather than grow with the text. */
  fill?: boolean
  /**
   * No border and no focus ring, for an editor that fills a page and is bounded by the page's
   * own lines; the caret and the active line show where typing goes.
   */
  bare?: boolean
  /** One of a notebook's cells: `bare`, and only as much around the text as a cell needs. */
  cell?: boolean
  autoFocus?: boolean
  className?: string
}) {
  const host = useRef<HTMLDivElement>(null)
  const editor = useRef<EditorView>(null)
  const names = useContext(NameTargetContext)
  const changed = useRef(onChange)
  const run = useRef(onRun)
  const escape = useRef(onEscape)
  const cursorChanged = useRef(onCursorChange)
  useLayoutEffect(() => {
    changed.current = onChange
    run.current = onRun
    escape.current = onEscape
    cursorChanged.current = onCursorChange
  })
  // What the editor was made with: later values are not applied, but for `label` and `name`.
  const [start] = useState({ attributes: new Compartment(), initial, language, label, name, fill, bare, cell, autoFocus })

  useEffect(() => {
    const view = new EditorView({
      parent: host.current ?? undefined,
      state: EditorState.create({
        doc: start.initial,
        extensions: [
          basicSetup,
          keymap.of([indentWithTab]),
          // Above the default keymap, where Mod-Enter inserts a blank line.
          Prec.highest(
            keymap.of([
              {
                key: 'Mod-Enter',
                run: () => {
                  if (!run.current) {
                    return false
                  }
                  run.current()
                  return true
                },
              },
              {
                key: 'Escape',
                run: () => {
                  if (!escape.current) {
                    return false
                  }
                  escape.current()
                  return true
                },
              },
            ]),
          ),
          theme,
          start.fill ? EditorView.theme({ '&': { height: '100%' } }) : [],
          // Above `theme`: of two themes, the one listed first wins.
          start.cell ? Prec.highest(cellTheme) : [],
          start.bare || start.cell ? Prec.highest(bareTheme) : [],
          syntaxHighlighting(highlightStyle),
          (start.language && LANGUAGES[start.language]?.()) || [],
          start.attributes.of(contentAttributes(start.label)),
          EditorView.updateListener.of((update) => {
            if (update.docChanged) {
              changed.current(update.state.doc.toString())
            }
            if (update.selectionSet) {
              names?.use(update.view)
            } else if (update.docChanged) {
              names?.changed(update.view)
            }
            if (update.selectionSet || update.docChanged) {
              const head = update.state.selection.main.head
              const line = update.state.doc.lineAt(head)
              cursorChanged.current?.({ line: line.number, column: head - line.from + 1 })
            }
          }),
        ],
      }),
    })
    editor.current = view
    const removeName = names?.add(view, { name: start.name, language: start.language, whole: !start.cell })
    if (start.autoFocus) {
      view.focus()
    }
    return () => {
      editor.current = null
      removeName?.()
      view.destroy()
    }
  }, [start, names])

  // A cell that moves has another number.
  useEffect(() => {
    if (editor.current) {
      names?.rename(editor.current, name)
      editor.current.dispatch({ effects: start.attributes.reconfigure(contentAttributes(label)) })
    }
  }, [names, name, start, label])

  return (
    <div
      ref={host}
      onFocus={() => editor.current && names?.use(editor.current)}
      onBlur={(event) => {
        if (editor.current && !event.currentTarget.contains(event.relatedTarget)) {
          onBlur?.(event.relatedTarget)
        }
      }}
      className={cn(fill && 'h-full min-h-0', className)}
    />
  )
}
