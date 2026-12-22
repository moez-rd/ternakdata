import { expect, test } from 'bun:test'
import { freeName, identifierOf, isIdentifier } from './names'

test('a namespace is suggested from a title', () => {
  expect(identifierOf('Shop DB')).toBe('shop_db')
  expect(identifierOf('2026 sales (EU)')).toBe('_2026_sales_eu')
  expect(identifierOf('!')).toBe('')
})

test('a suggested name is one no other object has, in any case', () => {
  expect(freeName('Shop DB', [])).toBe('Shop DB')
  expect(freeName('Shop DB', ['shop db', 'Shop DB 2'])).toBe('Shop DB 3')
})

test('a namespace is a SQL identifier', () => {
  expect(isIdentifier('shop_2')).toBe(true)
  expect(isIdentifier('2_shop')).toBe(false)
  expect(isIdentifier('shop-mart')).toBe(false)
  expect(isIdentifier('')).toBe(false)
})
