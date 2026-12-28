import react from '@vitejs/plugin-react';
import { defineConfig } from 'vite';

export default defineConfig({
  plugins: [react()],
  worker: { format: 'es' },
  build: { target: ['chrome100', 'edge100', 'firefox100', 'safari15.4'], chunkSizeWarningLimit: 1400 },
  server: { proxy: { '/api': 'http://127.0.0.1:8000' } },
});
