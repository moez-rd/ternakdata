import { describe, expect, test } from 'bun:test'
import type { Job, JobUpdate, Transformation } from '@/api/client'
import {
  changesOf,
  codeOfSearch,
  draftOf,
  hasProblems,
  isCodeMoved,
  isRepositoryMoved,
  newCode,
  newEachRun,
  newJobSearch,
  problemsOf,
  requestOf,
  runRequestOf,
  valuesOf,
  withFile,
  withType,
  type CodeValues,
  type JobFormValues,
} from './jobForm'

const CODE: CodeValues = { ...newCode('w1'), file: 'sales/reports/daily.py' }

const VALUES: JobFormValues = {
  displayName: ' Daily report ',
  runs: 'script',
  code: CODE,
  parameters: [],
  runAs: 'a1',
  catalog: '',
  namespace: '',
  ingestion: 'i1',
  transformation: 't1',
  each: newEachRun(),
  triggers: [{ kind: 'schedule', cron: '0 2 * * *', timezone: 'Asia/Jakarta' }],
  retries: 2,
  retryDelay: 30,
}

const SHARED = {
  display_name: 'Daily report',
  enabled: true,
  retries: 2,
  retry_delay_seconds: 30,
  triggers: [{ kind: 'schedule', cron: '0 2 * * *', timezone: 'Asia/Jakarta' }],
}

const withCode = (code: Partial<CodeValues>) => ({ ...VALUES, code: { ...CODE, ...code } })

describe('the file in the address of the form for a new job', () => {
  const workspaces = [
    { id: 'mine', private: true, builtin: true },
    { id: 'shared', private: false, builtin: true },
    { id: 'team', private: false, builtin: false },
  ]
  const files = ['sales/daily.py', 'sales/orders.sql']

  test('is read from text only', () => {
    expect(newJobSearch({ workspace: 'team', file: 'a.py', other: 1 })).toEqual({
      workspace: 'team',
      file: 'a.py',
    })
    expect(newJobSearch({ workspace: 7, file: ['a.py'] })).toStrictEqual({
      workspace: undefined,
      file: undefined,
    })
  })

  test('is filled in, with its own folder to publish', () => {
    const code = codeOfSearch({ workspace: 'team', file: 'sales/daily.py' }, workspaces, files)

    expect(code).toEqual({ ...newCode('team'), file: 'sales/daily.py' })
    expect(requestOf({ ...VALUES, code }).script?.code).toMatchObject({
      folder: 'sales',
      main: 'daily.py',
    })
  })

  test('is left out when it is not there, or cannot be run', () => {
    for (const file of [undefined, '', 'sales/gone.py', 'sales/orders.sql']) {
      expect(codeOfSearch({ workspace: 'team', file }, workspaces, files)).toEqual(newCode('team'))
    }
  })

  test('is left out with a workspace that is private or not there', () => {
    for (const workspace of [undefined, 'mine', 'gone']) {
      expect(codeOfSearch({ workspace, file: 'sales/daily.py' }, workspaces, files)).toEqual(
        newCode('shared'),
      )
    }
  })
})

describe('the request for a Python file or notebook', () => {
  test('of a workspace publishes the folder of the file', () => {
    expect(requestOf(VALUES)).toEqual({
      ...SHARED,
      script: {
        code: { kind: 'workspace', workspace_id: 'w1', folder: 'sales/reports', main: 'daily.py' },
        run_as_id: 'a1',
        catalog: null,
        namespace: null,
      },
      parameters: [],
    } as never)
  })

  test('of a workspace publishes all of it when asked, or for a file at its top', () => {
    const code = { kind: 'workspace', workspace_id: 'w1', folder: '' }

    expect(requestOf(withCode({ folder: '' })).script?.code).toEqual({
      ...code,
      main: 'sales/reports/daily.py',
    } as never)
    expect(requestOf(withCode({ file: 'check.ipynb' })).script?.code).toEqual({
      ...code,
      main: 'check.ipynb',
    } as never)
  })

  test('from Git names the repository, and sends a token only when there is one', () => {
    const git = withCode({
      from: 'git',
      url: ' https://github.com/team/reports.git ',
      ref: 'v2',
      gitFile: 'reports/daily.ipynb',
    })
    const { script } = requestOf(git)

    expect(script?.code).toEqual({
      kind: 'git',
      url: 'https://github.com/team/reports.git',
      ref: 'v2',
      main: 'reports/daily.ipynb',
    })
    expect(script?.code_secret).toBeNull()
    expect(
      requestOf({ ...git, code: { ...git.code, token: 'example' } }).script?.code_secret,
    ).toBe('example')
  })

  test('keeps the token of Git out of a job with workspace code', () => {
    expect(JSON.stringify(requestOf(withCode({ token: 'example' })))).not.toContain('example')
  })

  test('gives each parameter a value of its type', () => {
    const parameters: JobFormValues['parameters'] = [
      { name: 'region', type: 'string', value: '7' },
      { name: 'days', type: 'integer', value: '7' },
      { name: 'share', type: 'number', value: '0.5' },
      { name: 'dry', type: 'boolean', value: 'false' },
      { name: 'day', type: 'date', value: '2026-12-31' },
    ]

    expect(requestOf({ ...VALUES, parameters }).parameters).toEqual([
      { name: 'region', type: 'string', value: '7' },
      { name: 'days', type: 'integer', value: 7 },
      { name: 'share', type: 'number', value: 0.5 },
      { name: 'dry', type: 'boolean', value: false },
      { name: 'day', type: 'date', value: '2026-12-31' },
    ])
  })

  test('names the default catalog and namespace together, or neither', () => {
    expect(requestOf({ ...VALUES, catalog: 'mart', namespace: 'sales' }).script).toMatchObject({
      catalog: 'mart',
      namespace: 'sales',
    })
    expect(requestOf({ ...VALUES, namespace: 'sales' }).script).toMatchObject({
      catalog: null,
      namespace: null,
    })
  })
})

test('the request for an ingestion has its tables and nothing of the code', () => {
  const each = { ...VALUES.each, tables: ['orders'], fullRefresh: true }

  expect(requestOf({ ...VALUES, runs: 'ingestion', each })).toEqual({
    ...SHARED,
    target: { kind: 'ingestion', id: 'i1' },
    parameters: { tables: ['orders'], full_refresh: true },
  } as never)
})

describe('the request for a transformation', () => {
  const values: JobFormValues = {
    ...VALUES,
    runs: 'transformation',
    each: {
      ...VALUES.each,
      select: ' fct_sales+  tag:daily ',
      fullRefresh: true,
      values: { day: '2026-12-31' },
    },
  }

  test('of dbt has its command, and no full refresh for test', () => {
    expect(requestOf(values, 'dbt')).toMatchObject({
      target: { kind: 'transformation', id: 't1' },
      parameters: {
        command: 'build',
        select: ['fct_sales+', 'tag:daily'],
        exclude: [],
        full_refresh: true,
      },
    })
    const tested = { ...values, each: { ...values.each, command: 'test' as const } }
    expect(requestOf(tested, 'dbt').parameters).toMatchObject({ full_refresh: false })
  })

  test('of Python has its parameter values', () => {
    expect(requestOf(values, 'python').parameters).toEqual({
      parameters: { day: '2026-12-31' },
    })
  })
})

test('a run after another names its target', () => {
  const triggers: JobFormValues['triggers'] = [{ kind: 'after', target: 'script:j1' }]

  expect(requestOf({ ...VALUES, triggers }).triggers).toEqual([
    { kind: 'after', target: { kind: 'script', id: 'j1' } },
  ])
})

describe('what is wrong with the form', () => {
  test('nothing, when all is filled in', () => {
    expect(hasProblems(problemsOf(VALUES))).toBe(false)
    expect(hasProblems(problemsOf({ ...VALUES, runs: 'ingestion' }))).toBe(false)
  })

  test('is said by field', () => {
    const empty = { ...withCode({ file: '' }), displayName: ' ', runAs: '', catalog: 'mart' }

    expect(problemsOf(empty)).toEqual({
      displayName: 'Enter a display name.',
      file: 'Pick the file to run.',
      runAs: 'Pick a service account.',
      namespace: 'Enter a namespace.',
      parameters: [],
    })
  })

  test('counts only the fields that show', () => {
    const git = withCode({ from: 'git', file: '' })
    expect(hasProblems(problemsOf(git))).toBe(false)

    const ingestion: JobFormValues = {
      ...VALUES,
      runs: 'ingestion',
      runAs: '',
      parameters: [{ name: '', type: 'date', value: '' }],
    }
    expect(hasProblems(problemsOf(ingestion))).toBe(false)
  })

  test('names a target or tables that are missing', () => {
    const each = { ...VALUES.each, tables: [] }

    expect(problemsOf({ ...VALUES, runs: 'ingestion', each }).tables).toBe(
      'Pick at least one table.',
    )
    expect(problemsOf({ ...VALUES, runs: 'transformation', transformation: '' }).target).toBe(
      'Pick a transformation.',
    )
  })

  test('says which parameter has a wrong name or value', () => {
    const { parameters } = problemsOf({
      ...VALUES,
      parameters: [
        { name: 'day', type: 'date', value: '' },
        { name: 'day', type: 'integer', value: '1.5' },
        { name: '2nd', type: 'number', value: '' },
        { name: 'note', type: 'string', value: '' },
      ],
    })

    expect(parameters).toEqual([
      { name: undefined, value: 'Pick a date.' },
      { name: 'Another parameter has this name.', value: 'Enter a whole number.' },
      {
        name: 'Use small letters, digits and _, and do not start with a digit.',
        value: 'Enter a number, as in 12.5.',
      },
      { name: undefined, value: undefined },
    ])
  })
})

test('a parameter keeps its value under another type only when that takes it', () => {
  const days = { name: 'days', type: 'string', value: '7' } as const

  expect(withType(days, 'integer').value).toBe('7')
  expect(withType(days, 'date').value).toBe('')
  expect(withType(days, 'boolean').value).toBe('false')
  expect(withType({ ...days, type: 'boolean', value: 'true' }, 'string').value).toBe('')
})

test('another file keeps the folder to publish only while it is in it', () => {
  expect(withFile({ folder: null }, 'farm/milk.py').folder).toBeNull()
  expect(withFile({ folder: '' }, 'farm/milk.py').folder).toBe('')
  expect(withFile({ folder: 'sales' }, 'sales/old/daily.py').folder).toBe('sales')
  expect(withFile({ folder: 'sales' }, 'sales_old/daily.py').folder).toBeNull()
})

describe('a saved job', () => {
  const base = {
    id: 'j1',
    display_name: 'Daily report',
    enabled: false,
    retries: 1,
    retry_delay_seconds: 90,
    triggers: [
      { kind: 'schedule', cron: '@daily', timezone: 'UTC', next_run_at: null, target: null },
      {
        kind: 'after',
        cron: null,
        timezone: null,
        next_run_at: null,
        target: { kind: 'script', id: 'j2', display_name: 'Check orders' },
      },
    ],
  }
  const workspaceCode = {
    kind: 'workspace',
    workspace_id: 'w1',
    folder: 'sales/reports',
    main: 'daily.py',
  }
  const gitPlace = {
    kind: 'git',
    url: 'https://github.com/team/reports.git',
    ref: 'v2',
    main: 'reports/daily.ipynb',
  }
  const gitCode = { ...gitPlace, username: 'reader' }
  const scriptJob = (code: object, script: object = {}) =>
    ({
      ...base,
      target: { kind: 'script', id: 'j1', display_name: 'Daily report' },
      script: {
        code,
        has_code_secret: false,
        catalog: 'mart',
        namespace: 'sales',
        run_as: { id: 'a1', name: 'reports', enabled: true },
        ...script,
      },
      parameters: [
        { name: 'days', type: 'integer', value: 7 },
        { name: 'dry', type: 'boolean', value: false },
        { name: 'region', type: 'string', value: '' },
      ],
    }) as unknown as Job
  const targetJob = (kind: 'ingestion' | 'transformation', parameters: object) =>
    ({
      ...base,
      target: { kind, id: 'x1', display_name: 'Shop' },
      script: null,
      parameters,
    }) as unknown as Job

  const fromWorkspace = scriptJob(workspaceCode)
  const fromGit = scriptJob(gitCode, { has_code_secret: true })
  const ofIngestion = targetJob('ingestion', { tables: ['orders'], full_refresh: true })
  const dbt = { id: 'x1', kind: 'dbt' } as Transformation
  const ofDbt = targetJob('transformation', {
    command: 'run',
    select: ['a', 'b'],
    exclude: ['c'],
    full_refresh: true,
  })
  const python = {
    id: 'x1',
    kind: 'python',
    settings: { parameters: [{ name: 'day', type: 'date', default: null }] },
  } as unknown as Transformation
  const ofPython = targetJob('transformation', { parameters: { day: '2026-12-31' } })

  const SAVED: [string, Job, Transformation | undefined][] = [
    ['a file of a workspace', fromWorkspace, undefined],
    ['a file at the top of a workspace', scriptJob({ ...workspaceCode, folder: '' }), undefined],
    [
      'a file of a whole workspace',
      scriptJob({ ...workspaceCode, folder: '', main: 'sales/reports/daily.py' }),
      undefined,
    ],
    [
      'a file below the published folder',
      scriptJob({ ...workspaceCode, folder: 'sales', main: 'reports/daily.py' }),
      undefined,
    ],
    ['a file of Git', fromGit, undefined],
    ['a file without a default', scriptJob(gitCode, { catalog: null, namespace: null }), undefined],
    ['an ingestion', ofIngestion, undefined],
    ['all tables of an ingestion', targetJob('ingestion', { tables: null, full_refresh: false }), undefined],
    ['dbt', ofDbt, dbt],
    ['a Python transformation', ofPython, python],
  ]

  /** What changes when the form that opened with `job` holds these values. */
  const change = (
    job: Job,
    changed: Partial<JobFormValues>,
    transformation?: Transformation,
  ): JobUpdate =>
    changesOf(job, { ...valuesOf(job, transformation), ...changed }, transformation)

  const recode = (job: Job, code: Partial<CodeValues>) => ({
    code: { ...valuesOf(job).code, ...code },
  })

  test.each(SAVED)('with %s fills the form with what makes the same job', (_, job, transformation) => {
    const values = valuesOf(job, transformation)
    const request = requestOf(values, transformation?.kind)
    const { script } = job

    expect(request).toMatchObject({
      display_name: job.display_name,
      parameters: job.parameters,
      retries: 1,
      retry_delay_seconds: 90,
      triggers: [
        { kind: 'schedule', cron: '@daily', timezone: 'UTC' },
        { kind: 'after', target: { kind: 'script', id: 'j2' } },
      ],
    } as never)
    if (script) {
      // All but the user name of Git, which the form does not hold.
      expect(script.code).toMatchObject(request.script?.code as never)
      expect(request.script).toMatchObject({
        run_as_id: 'a1',
        catalog: script.catalog,
        namespace: script.namespace,
      } as never)
    } else {
      expect(request.target).toEqual({ kind: job.target.kind, id: 'x1' })
    }
    expect(hasProblems(problemsOf(values))).toBe(false)
  })

  test.each(SAVED)('with %s changes nothing when the form is left as it is', (_, job, transformation) => {
    expect(change(job, {}, transformation)).toEqual({})
  })

  test('never shows its token', () => {
    expect(valuesOf(fromGit).code).toMatchObject({ token: '', removeToken: false })
  })

  test('sends only what differs, and never whether it is enabled', () => {
    expect(change(fromWorkspace, { displayName: ' Report ' })).toEqual({ display_name: 'Report' })
    expect(change(fromWorkspace, { retries: 3 })).toEqual({ retries: 3 })
    expect(change(fromWorkspace, { triggers: [] })).toEqual({ triggers: [] })
    expect(change(fromWorkspace, { parameters: [] })).toEqual({ parameters: [] })
    expect(change(fromWorkspace, { runAs: 'a2' })).toEqual({ script: { run_as_id: 'a2' } })
  })

  test('sends what each run of an ingestion or a transformation does', () => {
    const tables = { ...valuesOf(ofIngestion).each, tables: null }
    expect(change(ofIngestion, { each: tables })).toEqual({
      parameters: { tables: null, full_refresh: true },
    })

    const tested = { ...valuesOf(ofDbt, dbt).each, command: 'test' as const }
    expect(change(ofDbt, { each: tested }, dbt)).toEqual({
      parameters: { command: 'test', select: ['a', 'b'], exclude: ['c'], full_refresh: false },
    })

    const day = { ...valuesOf(ofPython, python).each, values: { day: '2026-12-01' } }
    expect(change(ofPython, { each: day }, python)).toEqual({
      parameters: { parameters: { day: '2026-12-01' } },
    })
  })

  test('changes its default catalog and namespace together', () => {
    expect(change(fromWorkspace, { namespace: 'farm' })).toEqual({
      script: { catalog: 'mart', namespace: 'farm' },
    })
    expect(change(fromWorkspace, { catalog: '' })).toEqual({
      script: { catalog: null, namespace: null },
    })
  })

  test('sends the code of a workspace when its file or folder is another', () => {
    const file = recode(fromWorkspace, { file: 'sales/reports/weekly.ipynb' })
    expect(change(fromWorkspace, file)).toEqual({
      script: { code: { ...workspaceCode, main: 'weekly.ipynb' } },
    } as never)

    const whole = recode(fromWorkspace, { folder: '' })
    expect(change(fromWorkspace, whole)).toEqual({
      script: { code: { ...workspaceCode, folder: '', main: 'sales/reports/daily.py' } },
    } as never)

    expect(isCodeMoved(fromWorkspace, { ...valuesOf(fromWorkspace), ...whole })).toBe(true)
    expect(isCodeMoved(fromWorkspace, { ...valuesOf(fromWorkspace), retries: 5 })).toBe(false)
  })

  test('keeps the token and the user name of Git for the same repository', () => {
    expect(change(fromGit, recode(fromGit, { ref: 'main' }))).toEqual({
      script: { code: { ...gitCode, ref: 'main' } },
    } as never)
  })

  test('sends a token of Git only when one is typed, or the saved one is removed', () => {
    expect(change(fromGit, recode(fromGit, { token: 'example' }))).toEqual({
      script: { code_secret: 'example' },
    })
    expect(change(fromGit, recode(fromGit, { removeToken: true }))).toEqual({
      script: { code_secret: '' },
    })
  })

  test('leaves the token and the user name behind with another repository', () => {
    const moved = recode(fromGit, { url: 'https://git.example.com/reports.git' })

    expect(isRepositoryMoved(fromGit, { ...valuesOf(fromGit), ...moved })).toBe(true)
    expect(change(fromGit, moved)).toEqual({
      script: { code: { ...gitPlace, url: 'https://git.example.com/reports.git' } },
    } as never)
    expect(isRepositoryMoved(fromGit, valuesOf(fromGit))).toBe(false)
  })
})

test('a run with other values keeps the type of each parameter', () => {
  const drafts = [
    draftOf({ name: 'days', type: 'integer', value: 7 }),
    draftOf({ name: 'full', type: 'boolean', value: false }),
    draftOf({ name: 'region', type: 'string', value: 'all' }),
  ]
  expect(drafts.map(({ value }) => value)).toEqual(['7', 'false', 'all'])

  const changed = drafts.map((draft) => (draft.name === 'days' ? { ...draft, value: '30' } : draft))
  expect(runRequestOf(changed)).toEqual({ parameters: { days: 30, full: false, region: 'all' } })
})
