import { python } from '@codemirror/lang-python'
import { sql } from '@codemirror/lang-sql'
import { yaml } from '@codemirror/lang-yaml'
import { HighlightStyle, syntaxHighlighting } from '@codemirror/language'
import { EditorState, Prec, type Extension } from '@codemirror/state'
import { keymap } from '@codemirror/view'
import { indentWithTab } from '@codemirror/commands'
import { tags } from '@lezer/highlight'
import { basicSetup, EditorView } from 'codemirror'
import { useEffect, useLayoutEffect, useRef, useState } from 'react'
import { cn } from '@/lib/cn'

// Highlighting per a file type's `language`. One it does not name is edited as plain text.
const LANGUAGES: Record<string, () => Extension> = {
  sql: () => sql(),
  python: () => python(),
  yaml: () => yaml(),
}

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

const highlight = HighlightStyle.define([
  { tag: [tags.keyword, tags.operatorKeyword, tags.modifier, tags.controlKeyword], color: 'var(--code-keyword)' },
  { tag: [tags.string, tags.special(tags.string), tags.regexp], color: 'var(--code-string)' },
  { tag: [tags.number, tags.bool, tags.null, tags.atom], color: 'var(--code-number)' },
  { tag: [tags.comment, tags.lineComment, tags.blockComment], color: 'var(--code-comment)', fontStyle: 'italic' },
  { tag: [tags.function(tags.variableName), tags.function(tags.propertyName), tags.definition(tags.function(tags.variableName))], color: 'var(--code-function)' },
  { tag: [tags.typeName, tags.className, tags.standard(tags.name)], color: 'var(--code-type)' },
  { tag: tags.invalid, color: 'var(--danger)' },
])

/**
 * A CodeMirror editor. It starts from `initial` and owns its text from then on, telling
 * `onChange` of each edit; give it a new `key` to start it over. Tab indents: Esc, then
 * Tab, leaves it. With `onRun`, Ctrl+Enter (Cmd+Enter on a Mac) calls it.
 */
export function CodeMirror({
  initial,
  language,
  label,
  onChange,
  onRun,
  onEscape,
  onBlur,
  onCursorChange,
  fill = false,
  bare = false,
  autoFocus = false,
  className,
}: {
  initial: string
  language: string | null | undefined
  /** The accessible name of the text area. */
  label: string
  onChange: (content: string) => void
  onRun?: () => void
  onEscape?: () => void
  onBlur?: () => void
  onCursorChange?: (cursor: { line: number; column: number }) => void
  /** Fill the height of its container and scroll inside, rather than grow with the text. */
  fill?: boolean
  /**
   * No border and no focus ring, for an editor that fills a page and is bounded by the page's
   * own lines; the caret and the active line show where typing goes.
   */
  bare?: boolean
  autoFocus?: boolean
  className?: string
}) {
  const host = useRef<HTMLDivElement>(null)
  const active = useRef(false)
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
  // What the editor was made with: later values of these are not applied.
  const [start] = useState({ initial, language, label, fill, bare, autoFocus })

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
          start.bare ? Prec.highest(bareTheme) : [],
          syntaxHighlighting(highlight),
          (start.language && LANGUAGES[start.language]?.()) || [],
          EditorView.contentAttributes.of({ 'aria-label': start.label }),
          EditorView.updateListener.of((update) => {
            if (update.docChanged) {
              changed.current(update.state.doc.toString())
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
    active.current = true
    if (start.autoFocus) {
      view.focus()
    }
    return () => {
      active.current = false
      view.destroy()
    }
  }, [start])

  return (
    <div
      ref={host}
      onBlur={(event) => {
        if (active.current && !event.currentTarget.contains(event.relatedTarget)) {
          onBlur?.()
        }
      }}
      className={cn(fill && 'h-full min-h-0', className)}
    />
  )
}
