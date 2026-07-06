import path from 'node:path'
import { fileURLToPath } from 'node:url'

import { defineConfig, loadEnv, searchForWorkspaceRoot } from 'vite'
import react from '@vitejs/plugin-react'

/** Directory containing this config (frontend package root). */
const frontendDir = path.dirname(fileURLToPath(import.meta.url))

/** Env directory for `.env*` files — always the frontend package, not process.cwd(). */
const envDir = frontendDir

/**
 * `server.fs.allow` entries: workspace root (Vite-recommended) plus explicit frontend +
 * Linux container bind paths for Docker dev.
 */
function buildFsAllowList(): string[] {
  const workspaceRoot = searchForWorkspaceRoot(frontendDir)
  const seen = new Set<string>()
  const add = (p: string) => {
    const n = path.normalize(p)
    if (n) seen.add(n)
  }
  add(workspaceRoot)
  add(frontendDir)
  add(path.join(frontendDir, 'node_modules'))
  add('/app')
  add('/app/node_modules')
  add('/app/src')
  add('/app/index.html')
  return [...seen]
}

/** Backend routes proxied to API_TARGET (keep in sync with CI: scripts/vite-config-health.mjs). */
const PROXY_PREFIXES = [
  '/api',
  '/admin',
  '/auth',
  '/agents',
  '/settings',
  '/tasks',
  '/memory',
  '/metrics',
  '/logs',
  '/content',
  '/conversations',
  '/debates',
  '/rlhf-signals',
] as const

function buildDevProxy(apiTarget: string): Record<string, object> {
  const proxy: Record<string, object> = {}
  for (const prefix of PROXY_PREFIXES) {
    proxy[prefix] = {
      target: apiTarget,
      changeOrigin: true,
      secure: false,
      ...(prefix === '/api' ? { ws: true } : {}),
    }
  }
  return proxy
}

function resolveDevProfile(): 'default' | 'docker-optimized' {
  const p = process.env.LABORFORGE_VITE_PROFILE
  return p === 'docker-optimized' ? 'docker-optimized' : 'default'
}

function shouldUsePollingWatch(profile: 'default' | 'docker-optimized'): boolean {
  if (profile === 'docker-optimized') return true
  const v = process.env.CHOKIDAR_USEPOLLING ?? process.env.LABORFORGE_VITE_POLLING
  return v === 'true' || v === '1'
}

export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, envDir, 'VITE_')
  const API_TARGET = env.VITE_API_TARGET || 'http://localhost:8000'
  const profile = resolveDevProfile()
  const usePolling = shouldUsePollingWatch(profile)

  // Legacy vite.config.optimized.ts disabled HMR behind nginx/Docker WS issues; opt back in with LABORFORGE_VITE_HMR=1
  const hmrDisabled =
    profile === 'docker-optimized' && process.env.LABORFORGE_VITE_HMR !== '1'

  return {
    plugins: [react()],
    server: {
      host: '0.0.0.0',
      port: 3000,
      strictPort: true,
      // Explicit hosts (Vite still allows localhost / .localhost / IPs by default). Do not use a fully permissive allowedHosts setting (DNS rebinding).
      // Include Docker service hostnames used by internal API SEO shell fetches in dev.
      allowedHosts: ['laborforge.localhost', '.laborforge.localhost', 'host.docker.internal', 'frontend'],
      ...(hmrDisabled ? { hmr: false } : {}),
      warmup: {
        clientFiles: [
          './src/main.tsx',
          './src/App.tsx',
          './src/api/index.ts',
          './src/components/EcosystemProvider.tsx',
          './src/components/SessionManager.tsx',
          './src/components/PasswordGate.tsx',
          './src/components/ErrorBoundary.tsx',
          './src/theme.ts',
          './src/pages/LandingPage.tsx',
          './src/pages/AgentsPage.tsx',
          './src/pages/AgentEditPage.tsx',
          './src/pages/DashboardPage.tsx',
          './src/features/dashboard/DashboardView.tsx',
          './src/features/dashboard/panels/MetricsPanel.tsx',
        ],
      },
      watch: {
        usePolling,
        interval: usePolling ? 2000 : 5000,
        awaitWriteFinish: usePolling
          ? { stabilityThreshold: 500, pollInterval: 2000 }
          : { stabilityThreshold: 1000, pollInterval: 5000 },
        ignored: [
          '**/node_modules/**',
          '**/.git/**',
          '**/dist/**',
          '**/.vite/**',
          '**/logs/**',
          '**/coverage/**',
          '**/public/**',
          '**/*.map',
        ],
      },
      fs: {
        strict: true,
        allow: buildFsAllowList(),
      },
      proxy: buildDevProxy(API_TARGET),
    },
    optimizeDeps: {
      force: false,
      include: [
        'react',
        'react-dom',
        '@mui/material',
        '@mui/icons-material/Add',
        '@mui/icons-material/ArrowBack',
        '@mui/icons-material/Chat',
        '@mui/icons-material/Notifications',
        '@mui/icons-material/Search',
        '@mui/icons-material/SmartToy',
        '@mui/icons-material/Dashboard',
        '@mui/icons-material/People',
        '@mui/icons-material/Business',
        '@mui/icons-material/Insights',
        '@mui/icons-material/OpenInNew',
      ],
    },
    build: {
      target: 'esnext',
      minify: 'esbuild',
      rollupOptions: {
        output: {
          manualChunks: { vendor: ['react', 'react-dom'] },
        },
      },
    },
    esbuild: { target: 'esnext', legalComments: 'none' },
    css: {
      preprocessorMaxWorkers: true,
    },
  }
})
