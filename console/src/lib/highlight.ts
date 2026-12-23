import { python } from '@codemirror/lang-python'
import { sql } from '@codemirror/lang-sql'
import { yaml } from '@codemirror/lang-yaml'
import { HighlightStyle, type LanguageSupport } from '@codemirror/language'
import { highlightCode, tags } from '@lezer/highlight'

/** Highlighting per language, as file types and cells name it. Any other is plain text. */
export const LANGUAGES: Record<string, () => LanguageSupport> = {
  sql: () => sql(),
  python: () => python(),
  yaml: () => yaml(),
}

/** The colors of code, in editors and in code that is only shown. */
export const highlightStyle = HighlightStyle.define([
  {
    tag: [tags.keyword, tags.operatorKeyword, tags.modifier, tags.controlKeyword],
    class: 'text-(--code-keyword)',
  },
  { tag: [tags.string, tags.special(tags.string), tags.regexp], class: 'text-(--code-string)' },
  { tag: [tags.number, tags.bool, tags.null, tags.atom], class: 'text-(--code-number)' },
  { tag: [tags.comment, tags.lineComment, tags.blockComment], class: 'text-(--code-comment) italic' },
  {
    tag: [
      tags.function(tags.variableName),
      tags.function(tags.propertyName),
      tags.definition(tags.function(tags.variableName)),
    ],
    class: 'text-(--code-function)',
  },
  { tag: [tags.typeName, tags.className, tags.standard(tags.name)], class: 'text-(--code-type)' },
  { tag: tags.invalid, class: 'text-danger' },
])

/** A stretch of code of one color; `className` is empty for plain text. */
export interface CodeSpan {
  text: string
  className: string
}

/** Code as spans to show, line breaks included, without an editor. */
export function highlight(code: string, language: string | null | undefined): CodeSpan[] {
  const parser = language ? LANGUAGES[language]?.().language.parser : undefined
  if (!parser) {
    return [{ text: code, className: '' }]
  }
  const spans: CodeSpan[] = []
  highlightCode(
    code,
    parser.parse(code),
    highlightStyle,
    (text, className) => spans.push({ text, className }),
    () => spans.push({ text: '\n', className: '' }),
  )
  return spans
}
