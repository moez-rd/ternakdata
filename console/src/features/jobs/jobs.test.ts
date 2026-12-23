import { expect, test } from 'bun:test'
import type { Job, JobTrigger } from '@/api/client'
import { describeTrigger, whatRuns } from './jobs'

test('describeTrigger names a job by its name when it runs a file of its own', () => {
  const after = (kind: 'ingestion' | 'script') =>
    ({ kind: 'after', target: { kind, id: 'a', display_name: 'Daily' } }) as JobTrigger

  expect(describeTrigger(after('ingestion'))).toBe('after ingestion Daily')
  expect(describeTrigger(after('script'))).toBe('after job Daily')
})

test('whatRuns names the kind, and the file or the target', () => {
  const file = (main: string) =>
    ({ script: { code: { main } }, target: { kind: 'script', display_name: 'Daily' } }) as Job
  const target = (kind: 'ingestion' | 'transformation') =>
    ({ script: null, target: { kind, display_name: 'Shop orders' } }) as Job

  expect(whatRuns(file('reports/daily.ipynb'))).toEqual({
    icon: 'notebook',
    kind: 'Notebook',
    name: 'daily.ipynb',
  })
  expect(whatRuns(file('daily.py'))).toMatchObject({ kind: 'Python file', name: 'daily.py' })
  expect(whatRuns(target('ingestion'))).toMatchObject({ kind: 'Ingestion', name: 'Shop orders' })
  expect(whatRuns(target('transformation'))).toMatchObject({ kind: 'Transformation' })
})
