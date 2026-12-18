import preview from '#.storybook/preview'
import { Banner } from './Banner'

const meta = preview.meta({
  component: Banner,
  args: {
    tone: 'info',
    children: 'An ingestion needs a connection to read from. Create one first.',
  },
})

export const Info = meta.story()

export const Ok = meta.story({
  args: { tone: 'ok', children: 'Registered. Configure the app with this client ID.' },
})

export const Warn = meta.story({
  args: { tone: 'warn', children: 'The next run reloads every row, because the schema changed.' },
})

export const Fail = meta.story({
  args: {
    tone: 'fail',
    role: 'alert',
    children: 'Sign-in failed. Try again, or ask a platform administrator.',
  },
})

export const WithTitle = meta.story({
  args: {
    tone: 'warn',
    title: 'This project is not ready on the catalog server.',
    children: 'Last error: connection refused.',
  },
})

export const Dismissible = meta.story({
  args: { tone: 'ok', children: 'Deleted connection sales.', onDismiss: () => {} },
})
