#!/usr/bin/env node
/**
 * Sets LABORFORGE_VITE_PROFILE=docker-optimized then runs the Vite CLI.
 * Used by npm run dev:optimized (cross-platform, no cross-env).
 */
import { spawnSync } from 'node:child_process'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const __dirname = path.dirname(fileURLToPath(import.meta.url))
const frontendRoot = path.join(__dirname, '..')
process.env.LABORFORGE_VITE_PROFILE = 'docker-optimized'

const viteCli = path.join(frontendRoot, 'node_modules', 'vite', 'bin', 'vite.js')
const args = [viteCli, ...process.argv.slice(2)]
const r = spawnSync(process.execPath, args, {
  cwd: frontendRoot,
  stdio: 'inherit',
  env: process.env,
})
process.exit(r.status ?? 1)
