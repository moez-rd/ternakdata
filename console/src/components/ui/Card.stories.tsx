import preview from '#.storybook/preview'
import { Card } from './Card'

const meta = preview.meta({
  component: Card,
  args: {
    children: (
      <>
        <h2>Connection</h2>
        <p>PostgreSQL at db.internal:5432, database sales.</p>
      </>
    ),
  },
})

export const Default = meta.story()

export const Danger = meta.story({
  args: {
    tone: 'danger',
    children: (
      <>
        <h2>Delete project</h2>
        <p>Removes its catalogs, tables and runs. This cannot be undone.</p>
      </>
    ),
  },
})
