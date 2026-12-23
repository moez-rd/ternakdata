import { expect, test } from 'bun:test'
import { mayWriteNamespace } from './access'

test('write on a catalog covers all it holds', () => {
  const catalog = { may_write: true, writable_namespaces: [] }
  expect(mayWriteNamespace(catalog, [])).toBe(true)
  expect(mayWriteNamespace(catalog, ['raw'])).toBe(true)
})

test('write on a namespace covers those in it, without case, and nothing else', () => {
  const catalog = { may_write: false, writable_namespaces: [['raw'], ['ops', 'daily']] }
  expect(mayWriteNamespace(catalog, ['Raw'])).toBe(true)
  expect(mayWriteNamespace(catalog, ['raw', 'shop'])).toBe(true)
  expect(mayWriteNamespace(catalog, ['ops', 'daily'])).toBe(true)
  expect(mayWriteNamespace(catalog, ['ops'])).toBe(false)
  expect(mayWriteNamespace(catalog, ['raw_2'])).toBe(false)
  expect(mayWriteNamespace(catalog, [])).toBe(false)
})
