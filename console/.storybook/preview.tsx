import addonA11y from '@storybook/addon-a11y'
import addonDocs from '@storybook/addon-docs'
import addonThemes, { withThemeByClassName } from '@storybook/addon-themes'
import { definePreview } from '@storybook/react-vite'
import '@/index.css'
import { cn } from '@/lib/cn'
import { ThemedDocsContainer } from './ThemedDocsContainer'

export default definePreview({
  addons: [addonDocs(), addonA11y(), addonThemes()],
  decorators: [
    // Docs pages keep Storybook's own white background, so each story brings the
    // console's page colors with it. "side-by-side" renders the story twice: the dark
    // tokens follow the `.dark` class on any element, so the right pane is dark while
    // <html> stays light. Popups portalled to <body> still follow <html>. A fullscreen
    // story (a whole page) gets no padding, so a full-height page fits the frame.
    (Story, { globals, parameters }) => {
      const fullscreen = parameters.layout === 'fullscreen'
      if (globals.theme !== 'side-by-side') {
        return (
          <div className={cn('bg-bg text-text', !fullscreen && 'p-4')}>
            <Story />
          </div>
        )
      }
      return (
        <div className="grid grid-cols-2">
          {['light', 'dark'].map((theme) => (
            <div key={theme} className={cn(theme, 'bg-bg text-text', !fullscreen && 'p-4')}>
              <p className={cn('text-xs text-muted', fullscreen ? 'm-0 px-4 py-2' : 'mb-3')}>{theme}</p>
              <Story />
            </div>
          ))}
        </div>
      )
    },
    // The same classes the console sets on <html> to force a theme (see src/index.css).
    withThemeByClassName({
      themes: { light: 'light', dark: 'dark', 'side-by-side': 'light' },
      defaultTheme: 'light',
    }),
  ],
  parameters: {
    layout: 'padded',
    docs: { container: ThemedDocsContainer },
    // Fail the a11y panel, and the tests, on any violation, such as low contrast.
    a11y: { test: 'error' },
  },
  tags: ['autodocs'],
})
