import { defineMain } from '@storybook/react-vite/node'

export default defineMain({
  framework: '@storybook/react-vite',
  stories: ['../src/**/*.stories.tsx'],
  addons: ['@storybook/addon-docs', '@storybook/addon-a11y', '@storybook/addon-themes'],
  core: { disableTelemetry: true },
  // Storybook reuses vite.config.ts. Stories render outside the app, so they need neither
  // the router's route generation nor the /console/ base the control plane serves under.
  viteFinal: (config) => ({
    ...config,
    base: undefined,
    plugins: config.plugins?.flat().filter(
      (plugin) => !(plugin && 'name' in plugin && plugin.name.startsWith('tanstack')),
    ),
  }),
})
