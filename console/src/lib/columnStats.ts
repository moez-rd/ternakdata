/**
 * Statistics of one column of rows, as the API gives them: worked out in the browser from the
 * rows it already has. Decimals, dates and timestamps come as strings, and a float that JSON
 * cannot hold (NaN, infinity) as the string Python writes for it, such as "nan" or "inf".
 */

/** How a column is summed up, from its Spark SQL type. */
export type ColumnKind = 'number' | 'string' | 'boolean' | 'time' | 'other'

export function columnKind(type: string): ColumnKind {
  const name = type.trim().toLowerCase()
  if (/^(tinyint|smallint|int|integer|bigint|byte|short|long|float|double|real|decimal|numeric|dec)\b/.test(name)) {
    return 'number'
  }
  if (/^(string|varchar|char)\b/.test(name)) {
    return 'string'
  }
  if (name === 'boolean') {
    return 'boolean'
  }
  if (/^(date|timestamp)/.test(name)) {
    return 'time'
  }
  return 'other'
}

/** The bars of a histogram, of equal width between the lowest and the highest value. */
export const HISTOGRAM_BINS = 10

/** A value and how many rows hold it. */
export interface ValueCount {
  value: string
  count: number
}

interface Counts {
  /** The rows shown, nulls included: every share is of these. */
  rows: number
  nulls: number
}

export type ColumnStats = Counts &
  (
    | {
        kind: 'number'
        /** The lowest and highest finite values, written as in the cells. */
        min?: string
        max?: string
        mean?: number
        /** NaN and infinity: left out of min, max, mean and the histogram. */
        notFinite: number
        histogram: number[]
      }
    | {
        kind: 'string'
        distinct: number
        /** The five most common values, most common first. */
        top: ValueCount[]
        /** The values that are not among the three most common, for the bar. */
        rest: number
        /** False when more than half of the values are distinct: the bar would say nothing. */
        showBar: boolean
      }
    | { kind: 'boolean'; trueCount: number; falseCount: number }
    | {
        kind: 'time'
        /** As in the cells. */
        earliest?: string
        latest?: string
        histogram: number[]
      }
    | { kind: 'other' }
  )

/** The statistics of the values of one column, by the column's Spark SQL type. */
export function columnStats(type: string, values: readonly unknown[]): ColumnStats {
  const present = values.filter((value) => value !== null && value !== undefined)
  const counts: Counts = { rows: values.length, nulls: values.length - present.length }
  const kind = columnKind(type)

  switch (kind) {
    case 'number':
      return { kind, ...counts, ...numberStats(present) }
    case 'string':
      return { kind, ...counts, ...stringStats(present) }
    case 'boolean': {
      const trueCount = present.filter((value) => value === true || value === 'true').length
      return { kind, ...counts, trueCount, falseCount: present.length - trueCount }
    }
    case 'time':
      return { kind, ...counts, ...timeStats(present) }
    case 'other':
      return { kind, ...counts }
  }
}

function numberStats(present: unknown[]) {
  let min: { text: string; value: number } | undefined
  let max: { text: string; value: number } | undefined
  let sum = 0
  const finite: number[] = []
  for (const value of present) {
    const number = typeof value === 'number' ? value : Number(value)
    if (!Number.isFinite(number)) {
      continue
    }
    finite.push(number)
    sum += number
    if (!min || number < min.value) {
      min = { text: String(value), value: number }
    }
    if (!max || number > max.value) {
      max = { text: String(value), value: number }
    }
  }
  return {
    min: min?.text,
    max: max?.text,
    mean: finite.length > 0 ? sum / finite.length : undefined,
    notFinite: present.length - finite.length,
    histogram: histogram(finite, min?.value, max?.value),
  }
}

function stringStats(present: unknown[]) {
  const counts = new Map<string, number>()
  for (const value of present) {
    const text = String(value)
    counts.set(text, (counts.get(text) ?? 0) + 1)
  }
  const ranked = [...counts].sort((a, b) => b[1] - a[1]).map(([value, count]) => ({ value, count }))
  const topThree = ranked.slice(0, 3).reduce((sum, { count }) => sum + count, 0)
  return {
    distinct: counts.size,
    top: ranked.slice(0, 5),
    rest: present.length - topThree,
    showBar: present.length > 0 && counts.size <= present.length / 2,
  }
}

function timeStats(present: unknown[]) {
  let earliest: { text: string; time: number } | undefined
  let latest: { text: string; time: number } | undefined
  const times: number[] = []
  for (const value of present) {
    const text = String(value)
    const time = Date.parse(text)
    if (Number.isNaN(time)) {
      continue
    }
    times.push(time)
    if (!earliest || time < earliest.time) {
      earliest = { text, time }
    }
    if (!latest || time > latest.time) {
      latest = { text, time }
    }
  }
  return {
    earliest: earliest?.text,
    latest: latest?.text,
    histogram: histogram(times, earliest?.time, latest?.time),
  }
}

/** How many values fall in each bar. One bar when every value is the same; none without values. */
function histogram(values: number[], low: number | undefined, high: number | undefined): number[] {
  if (values.length === 0 || low === undefined || high === undefined) {
    return []
  }
  if (high === low) {
    return [values.length]
  }
  const bins: number[] = Array.from({ length: HISTOGRAM_BINS }, () => 0)
  for (const value of values) {
    const bin = Math.min(HISTOGRAM_BINS - 1, Math.floor(((value - low) / (high - low)) * HISTOGRAM_BINS))
    bins[bin] = (bins[bin] ?? 0) + 1
  }
  return bins
}

/** A share as a whole percent; never 0% or 100% for a share that is neither. */
export function formatShare(count: number, of: number): string {
  if (of === 0) {
    return '0%'
  }
  const percent = (count / of) * 100
  if (percent > 0 && percent < 1) {
    return '<1%'
  }
  if (percent > 99 && percent < 100) {
    return '>99%'
  }
  return `${Math.round(percent)}%`
}

/** A mean: two decimals from 1 up, three significant digits below. */
export function formatMean(mean: number): string {
  return Math.abs(mean) >= 1 || mean === 0
    ? mean.toLocaleString('en-US', { maximumFractionDigits: 2 })
    : mean.toLocaleString('en-US', { maximumSignificantDigits: 3 })
}

export function formatCount(count: number): string {
  return count.toLocaleString('en-US')
}
