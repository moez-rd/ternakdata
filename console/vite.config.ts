import { fileURLToPath, URL } from 'node:url'
import tailwindcss from '@tailwindcss/vite'
import { tanstackRouter } from '@tanstack/router-plugin/vite'
import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

// https://vite.dev/config/
export default defineConfig({
  // The control plane serves the built console under /console (CONSOLE_DIR), next to /api.
  // The dev server uses the same prefix, so URLs match in both.
  base: '/console/',
  resolve: {
    alias: {
      '@': fileURLToPath(new URL('./src', import.meta.url)),
    },
  },
  devtools: {
    // Remove this `apply` property to enable devtools for build as well
    apply: 'serve',
  },
  // The router plugin must come before react(): it generates src/routeTree.gen.ts.
  plugins: [tanstackRouter({ target: 'react', autoCodeSplitting: true }), tailwindcss(), react()],
  server: {
    // Same origin as the console in development, so the control plane needs no CORS and
    // the login cookie is set for this origin. /auth is the login with the IdP.
    // changeOrigin false (the shorthand form turns it on): the control plane must see the
    // browser's Host, to send the IdP back here after login and to check the Origin header.
    proxy: {
      '/api': { target: 'http://127.0.0.1:8000', changeOrigin: false },
      '/auth': { target: 'http://127.0.0.1:8000', changeOrigin: false },
    },
  },
})
