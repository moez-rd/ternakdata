import { expect, test } from 'bun:test'
import { columnKind, columnStats, formatMean, formatShare, HISTOGRAM_BINS } from './columnStats'

test('a column is summed up by its Spark SQL type', () => {
  expect(columnKind('bigint')).toBe('number')
  expect(columnKind('decimal(12,2)')).toBe('number')
  expect(columnKind('double')).toBe('number')
  expect(columnKind('string')).toBe('string')
  expect(columnKind('varchar(10)')).toBe('string')
  expect(columnKind('boolean')).toBe('boolean')
  expect(columnKind('date')).toBe('time')
  expect(columnKind('timestamp_ntz')).toBe('time')
  expect(columnKind('array<string>')).toBe('other')
  expect(columnKind('struct<a:int>')).toBe('other')
  expect(columnKind('binary')).toBe('other')
  expect(columnKind('interval day to second')).toBe('other')
})

test('a number column has min, max, mean and a histogram of ten bars', () => {
  const stats = columnStats('int', [1, 2, 3, 4, 10, null])
  expect(stats).toMatchObject({ kind: 'number', rows: 6, nulls: 1, min: '1', max: '10', mean: 4, notFinite: 0 })
  if (stats.kind !== 'number') throw new Error('not a number column')
  expect(stats.histogram).toHaveLength(HISTOGRAM_BINS)
  expect(stats.histogram.reduce((a, b) => a + b, 0)).toBe(5)
  expect(stats.histogram[0]).toBe(1)
  expect(stats.histogram[HISTOGRAM_BINS - 1]).toBe(1)
})

test('min and max of a decimal are written as in the cells', () => {
  const stats = columnStats('decimal(12,2)', ['20.50', '3.10', '100.00'])
  expect(stats).toMatchObject({ min: '3.10', max: '100.00' })
})

test('NaN and infinity are counted apart, and left out of the rest', () => {
  const stats = columnStats('double', [1.5, 'nan', 'inf', '-inf', 2.5])
  expect(stats).toMatchObject({ min: '1.5', max: '2.5', mean: 2, notFinite: 3 })
  if (stats.kind !== 'number') throw new Error('not a number column')
  expect(stats.histogram.reduce((a, b) => a + b, 0)).toBe(2)
})

test('a number column with one value, only nulls or no finite number has no error', () => {
  expect(columnStats('int', [7, 7, 7])).toMatchObject({ min: '7', max: '7', mean: 7, histogram: [3] })
  expect(columnStats('int', [null, null])).toMatchObject({ nulls: 2, min: undefined, histogram: [] })
  expect(columnStats('double', ['nan', 'inf'])).toMatchObject({ notFinite: 2, mean: undefined, histogram: [] })
  expect(columnStats('int', [])).toMatchObject({ rows: 0, nulls: 0, histogram: [] })
})

test('a string column has its distinct count and five most common values', () => {
  const values = ['a', 'a', 'a', 'b', 'b', 'c', 'd', 'a', 'b', 'e', 'f', null]
  const stats = columnStats('string', values)
  if (stats.kind !== 'string') throw new Error('not a string column')
  expect(stats.distinct).toBe(6)
  expect(stats.top.map(({ value }) => value)).toEqual(['a', 'b', 'c', 'd', 'e'])
  expect(stats.top[0]).toEqual({ value: 'a', count: 4 })
  expect(stats.rest).toBe(11 - 4 - 3 - 1)
  expect(stats.nulls).toBe(1)
})

test('a string column with more than half of its values distinct has no bar', () => {
  expect(columnStats('string', ['a', 'a', 'b', 'b'])).toMatchObject({ showBar: true })
  expect(columnStats('string', ['a', 'b', 'c', 'c'])).toMatchObject({ showBar: false })
  expect(columnStats('string', [null, null])).toMatchObject({ distinct: 0, showBar: false, top: [] })
})

test('an empty string is a value of its own', () => {
  expect(columnStats('string', ['', '', 'x'])).toMatchObject({ distinct: 2, top: [{ value: '', count: 2 }, { value: 'x', count: 1 }] })
})

test('a boolean column counts true and false', () => {
  expect(columnStats('boolean', [true, false, true, null])).toMatchObject({ trueCount: 2, falseCount: 1, nulls: 1 })
})

test('a date column has its earliest and latest values as in the cells', () => {
  const stats = columnStats('timestamp', ['2026-12-03T08:00:00', '2026-12-01T07:00:00', null, '2026-12-20T09:30:00'])
  expect(stats).toMatchObject({ earliest: '2026-12-01T07:00:00', latest: '2026-12-20T09:30:00', nulls: 1 })
  if (stats.kind !== 'time') throw new Error('not a time column')
  expect(stats.histogram).toHaveLength(HISTOGRAM_BINS)
  expect(columnStats('date', ['2026-12-01'])).toMatchObject({ histogram: [1] })
})

test('an array, map or struct column counts only its nulls', () => {
  expect(columnStats('array<string>', [['a'], null, []])).toEqual({ kind: 'other', rows: 3, nulls: 1 })
})

test('a share is never 0% or 100% unless it is', () => {
  expect(formatShare(0, 10)).toBe('0%')
  expect(formatShare(1, 1000)).toBe('<1%')
  expect(formatShare(999, 1000)).toBe('>99%')
  expect(formatShare(10, 10)).toBe('100%')
  expect(formatShare(1, 3)).toBe('33%')
  expect(formatShare(0, 0)).toBe('0%')
})

test('a mean keeps two decimals, or three significant digits below 1', () => {
  expect(formatMean(1234.5678)).toBe('1,234.57')
  expect(formatMean(0.000123456)).toBe('0.000123')
  expect(formatMean(0)).toBe('0')
})
