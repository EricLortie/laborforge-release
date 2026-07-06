#!/usr/bin/env node
/**
 * CI/local guard: single source of truth for dev proxy + Vite security baseline.
 * Run: node scripts/vite-config-health.mjs (from frontend/)
 */
import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const __dirname = path.dirname(fileURLToPath(import.meta.url))
const configPath = path.join(__dirname, '..', 'vite.config.ts')
const src = fs.readFileSync(configPath, 'utf8')

const checks = [
  {
    name: 'uses searchForWorkspaceRoot for fs.allow',
    ok: src.includes('searchForWorkspaceRoot'),
  },
  {
    name: 'loadEnv uses envDir (frontend package root)',
    ok: /loadEnv\(\s*mode\s*,\s*envDir/.test(src),
  },
  {
    name: 'forbids permissive allowedHosts: true',
    ok: !/allowedHosts:\s*true\b/.test(src),
  },
  {
    name: '/api proxy includes ws: true',
    ok: src.includes("'/api'") && src.includes('ws: true'),
  },
  {
    name: 'PROXY_PREFIXES includes all legacy routes',
    ok: ['/admin', '/auth', '/rlhf-signals'].every((r) => src.includes(`'${r}'`)),
  },
]

let failed = false
for (const { name, ok } of checks) {
  if (!ok) {
    console.error(`FAIL: ${name}`)
    failed = true
  } else {
    console.log(`ok: ${name}`)
  }
}

if (failed) {
  console.error(`\nvite-config-health: fix ${configPath}`)
  process.exit(1)
}

console.log('vite-config-health: all checks passed')
