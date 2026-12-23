import { ensureSyntaxTree, syntaxTree } from '@codemirror/language'
import type { EditorState } from '@codemirror/state'
import { quoteIdentifier } from '../../catalogs/paths'

/** A name of the catalog, to put into an editor's text. */
export type CatalogName =
  | { kind: 'table'; /** Its catalog, namespace levels and own name. */ path: string[] }
  | { kind: 'column'; name: string }

/** What the reader calls it: its last part. */
export const shortName = (name: CatalogName) => (name.kind === 'table' ? (name.path.at(-1) ?? '') : name.name)

/**
 * The text that puts `name` in place of `from`–`to`, as someone would type it there: quoted as
 * SQL or Python needs, and apart from the words around it. `follows` says that a name of the
 * same kind was put right before it, so that the two become a list.
 */
export function insertedText(
  state: EditorState,
  { from, to }: { from: number; to: number },
  name: CatalogName,
  { language, follows = false }: { language: string | null | undefined; follows?: boolean },
): { insert: string; /** Where the name ends. */ cursor: number } {
  const quoted = isInString(state, from)
  const sql = name.kind === 'table' ? name.path.map(quoteIdentifier).join('.') : quoteIdentifier(name.name)
  // A string of its own holds a column's bare name, as `df["unit price"]` takes it.
  const text = language === 'python' && !quoted ? JSON.stringify(name.kind === 'table' ? sql : name.name) : sql

  const before = state.sliceDoc(Math.max(0, from - 2), from)
  const after = state.sliceDoc(to, to + 2)
  // Inside a string, a quote is its edge and not a word.
  const lead = follows ? ', ' : (quoted ? /[\p{L}\p{N}_`)\]*]$/u : /[\p{L}\p{N}_`)\]*"']$/u).test(before) ? ' ' : ''
  const trail = (quoted ? /^[\p{L}\p{N}_`]/u : /^[\p{L}\p{N}_`"']/u).test(after) ? ' ' : ''
  return { insert: lead + text + trail, cursor: from + lead.length + text.length }
}

/** Whether what is typed at `pos` becomes part of a string, in the languages that have them. */
function isInString(state: EditorState, pos: number): boolean {
  const tree = ensureSyntaxTree(state, pos, 200) ?? syntaxTree(state)
  for (let node: typeof tree.topNode | null = tree.resolveInner(pos, -1); node; node = node.parent) {
    // The code in an f-string's braces.
    if (node.name === 'FormatReplacement') {
      return false
    }
    if (/^(String|FormatString|QuotedLiteral)$/.test(node.name) && node.from < pos) {
      return pos < node.to || !isClosed(state.sliceDoc(node.from, node.to))
    }
  }
  return false
}

/** Whether a string's text has its closing quote: one still being written has none. */
function isClosed(text: string): boolean {
  const open = /^[a-z]*("""|'''|"|')/i.exec(text)
  if (!open) {
    return true
  }
  const body = text.slice(open[0].length)
  return body.endsWith(open[1]) && !/(^|[^\\])\\(\\\\)*$/.test(body.slice(0, -open[1].length))
}
