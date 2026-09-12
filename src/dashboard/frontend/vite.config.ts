import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: {
      '/api': {
        target: 'http://localhost:8008',
        changeOrigin: true,
      },
      '/ws': {
        target: 'ws://localhost:8008',
        ws: true,
      },
    },
  },
  build: {
    outDir: 'dist',
    rollupOptions: {
      output: {
        // Keep recharts (the biggest dep) in its own chunk so the main
        // bundle stays under Vite's 500 kB warning threshold.
        manualChunks: {
          charts: ['recharts'],
        },
      },
    },
    // recharts alone is 550 kB (un-minified math-lib); the entry chunk is
    // now 33 kB, so this threshold just silences the known vendor chunk.
    chunkSizeWarningLimit: 600,
  },
})
