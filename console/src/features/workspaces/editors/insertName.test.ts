import { describe, expect, test } from 'bun:test'
import { EditorState } from '@codemirror/state'
import { insertedText, type CatalogName } from './insertName'
import { LANGUAGES } from '../../../lib/highlight'

const ORDERS: CatalogName = { kind: 'table', path: ['lab', 'shop', 'orders'] }
const AMOUNT: CatalogName = { kind: 'column', name: 'amount' }

/** The text after an insert at `|`, or over what is between two of them, with `|` where the name ends. */
function insert(marked: string, name: CatalogName, language: string | null = 'sql', follows = false): string {
  const [before, ...rest] = marked.split('|')
  const selected = rest.length > 1 ? rest[0] : ''
  const after = rest.at(-1) ?? ''
  const state = EditorState.create({
    doc: before + selected + after,
    extensions: language ? LANGUAGES[language]() : [],
  })
  const range = { from: before.length, to: before.length + selected.length }
  const { insert, cursor } = insertedText(state, range, name, { language, follows })
  const text = before + insert + after
  return `${text.slice(0, cursor)}|${text.slice(cursor)}`
}

describe('in SQL', () => {
  test('a table has its full name, a column its own', () => {
    expect(insert('select * from |', ORDERS)).toBe('select * from lab.shop.orders|')
    expect(insert('select |', AMOUNT)).toBe('select amount|')
  })

  test('names that are not plain words get backticks', () => {
    expect(insert('from |', { kind: 'table', path: ['lab', 'shop', '2026 orders'] })).toBe('from lab.shop.`2026 orders`|')
    expect(insert('select |', { kind: 'column', name: 'unit price' })).toBe('select `unit price`|')
    expect(insert('select |', { kind: 'column', name: 'a`b' })).toBe('select `a``b`|')
  })

  test('a name after another of its kind makes a list', () => {
    expect(insert('select order_id, status|', AMOUNT, 'sql', true)).toBe('select order_id, status, amount|')
    expect(insert('select status| from t', AMOUNT, 'sql', true)).toBe('select status, amount| from t')
  })

  test('a space keeps it apart from the words around it', () => {
    expect(insert('select|', AMOUNT)).toBe('select amount|')
    expect(insert('select |from t', AMOUNT)).toBe('select amount| from t')
    expect(insert('select `a b`|', AMOUNT)).toBe('select `a b` amount|')
    expect(insert('select é|', AMOUNT)).toBe('select é amount|')
  })

  test('no space after a dot, a comma or a bracket', () => {
    expect(insert('select o.|', AMOUNT)).toBe('select o.amount|')
    expect(insert('select a,|', AMOUNT)).toBe('select a,amount|')
    expect(insert('select sum(|)', AMOUNT)).toBe('select sum(amount|)')
    expect(insert('select\n|\nfrom t', AMOUNT)).toBe('select\namount|\nfrom t')
  })

  test('selected text is replaced', () => {
    expect(insert('select |status| from t', AMOUNT)).toBe('select amount| from t')
  })

  test('no space between a name and the quotes around it', () => {
    expect(insert("where name = '|'", AMOUNT)).toBe("where name = 'amount|'")
  })
})

describe('in Python', () => {
  const python = (marked: string, name: CatalogName, follows = false) => insert(marked, name, 'python', follows)

  test('a name outside quotes gets quotes', () => {
    expect(python('spark.table(|)', ORDERS)).toBe('spark.table("lab.shop.orders"|)')
    expect(python('orders[|]', { kind: 'column', name: 'unit price' })).toBe('orders["unit price"|]')
    expect(python('|', { kind: 'table', path: ['lab', 'shop', '2026 orders'] })).toBe('"lab.shop.`2026 orders`"|')
  })

  test('a name inside quotes gets none of its own', () => {
    expect(python('spark.table("|")', ORDERS)).toBe('spark.table("lab.shop.orders|")')
    expect(python("spark.table('|')", ORDERS)).toBe("spark.table('lab.shop.orders|')")
    expect(python('spark.table("|', ORDERS)).toBe('spark.table("lab.shop.orders|')
    expect(python('spark.sql("""\n  select |\n  from t\n""")', AMOUNT)).toBe(
      'spark.sql("""\n  select amount|\n  from t\n""")',
    )
    expect(python('spark.sql(f"select | from {table}")', AMOUNT)).toBe('spark.sql(f"select amount| from {table}")')
  })

  test('the code in an f-string and what follows a string are outside', () => {
    expect(python('f"{|}"', AMOUNT)).toBe('f"{"amount"|}"')
    expect(python('x = "a", |', AMOUNT)).toBe('x = "a", "amount"|')
    expect(python('print("a\\"") + |', AMOUNT)).toBe('print("a\\"") + "amount"|')
  })

  test('several in a row make a list, in and out of quotes', () => {
    expect(python('orders.select("status"|)', AMOUNT, true)).toBe('orders.select("status", "amount"|)')
    expect(python('spark.sql("select status|")', AMOUNT, true)).toBe('spark.sql("select status, amount|")')
  })
})

test('any other text takes a name as SQL does', () => {
  const spaced: CatalogName = { kind: 'table', path: ['lab', 'shop', '2026 orders'] }
  expect(insert('table: |', spaced, 'yaml')).toBe('table: lab.shop.`2026 orders`|')
  expect(insert('Rows of|', ORDERS, null)).toBe('Rows of lab.shop.orders|')
})
