#!/usr/bin/env node
/**
 * Stands up an ISOLATED Vite dev server for the CURRENT git worktree's
 * frontend, proxying backend calls to the already-running dev API.
 *
 * Why this exists: the shared dev surfaces — the docker frontend (:17003) and
 * `laborforge.localhost` — bind-mount the MAIN checkout (C:\Dev\Code\laborforge),
 * NOT `.claude/worktrees/<name>`. So edits made in a worktree never appear there
 * and you can chase a phantom "stale" bug. This serves the worktree's own code on
 * a spare port, proxies `/api` (+ the other backend routes) to the real running
 * backend, and is fully isolated — it does not disturb the docker frontend.
 *
 * Used by `npm run dev:worktree` (cross-platform, no cross-env dependency).
 *
 *   Port:       LF_WORKTREE_PORT env, or `-- --port <n>`        (default 17004)
 *   API target: VITE_API_TARGET env                             (default http://localhost:17000)
 *               17000 is the dev API container's published port — `docker ps`
 *               shows `laborforge-dev-api-1  127.0.0.1:17000->8000`.
 *
 * Stop it with Ctrl-C. Agents: run it in the background, drive http://localhost:<port>
 * with the browser tools, then stop the background task when done.
 */
import { spawnSync } from 'node:child_process'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const __dirname = path.dirname(fileURLToPath(import.meta.url))
const frontendRoot = path.join(__dirname, '..')

const apiTarget = process.env.VITE_API_TARGET || 'http://localhost:17000'
const port = process.env.LF_WORKTREE_PORT || '17004'

// Proxy to the running dev API, and force HMR on in case a profile disabled it.
process.env.VITE_API_TARGET = apiTarget
process.env.LABORFORGE_VITE_HMR = '1'

const passthrough = process.argv.slice(2)
const hasExplicitPort = passthrough.includes('--port')
const shownPort = hasExplicitPort ? passthrough[passthrough.indexOf('--port') + 1] : port
const viteArgs = [...(hasExplicitPort ? [] : ['--port', port]), ...passthrough]

console.log(`
  LaborForge — isolated worktree Vite
  -----------------------------------
  Serving THIS worktree's frontend:  http://localhost:${shownPort}
  Proxying /api (+ backend routes):  ${apiTarget}
  Isolated — does NOT touch the docker frontend (:17003) or the main checkout.
  (vite.config uses strictPort: if the port is taken it will error — rerun with
   'npm run dev:worktree -- --port <other>'.)
  Stop with Ctrl-C when done.
`)

const viteCli = path.join(frontendRoot, 'node_modules', 'vite', 'bin', 'vite.js')
const r = spawnSync(process.execPath, [viteCli, ...viteArgs], {
  cwd: frontendRoot,
  stdio: 'inherit',
  env: process.env,
})
process.exit(r.status ?? 1)
