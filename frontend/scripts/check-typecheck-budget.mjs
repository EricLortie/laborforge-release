#!/usr/bin/env node
/**
 * Ratcheting typecheck budget: `tsc --noEmit` with a tracked ceiling on the
 * pre-existing error count.
 *
 * The frontend was never typecheckable until June 2026 (TS2688 aborted every
 * run), so 814 real errors accumulated. They cannot be fixed in one PR, but
 * new ones must not ship. This script fails when the error count EXCEEDS the
 * budget in typecheck-budget.json and nags (without failing) when it drops
 * below, so the ceiling only ever ratchets down.
 *
 * Run:    npm run typecheck:budget            (from frontend/)
 * Ratchet: npm run typecheck:budget -- --update
 * Burn-down plan: docs/development/FRONTEND_TYPECHECK_BURNDOWN.md
 */
import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { spawnSync } from 'node:child_process'

const __dirname = path.dirname(fileURLToPath(import.meta.url))
const frontendRoot = path.join(__dirname, '..')
const budgetPath = path.join(frontendRoot, 'typecheck-budget.json')

const args = process.argv.slice(2)
const update = args.includes('--update')
const force = args.includes('--force')

const budget = JSON.parse(fs.readFileSync(budgetPath, 'utf8'))
if (!Number.isInteger(budget.maxErrors) || budget.maxErrors < 0) {
  console.error(`typecheck-budget: maxErrors in ${budgetPath} must be a non-negative integer`)
  process.exit(1)
}

console.log('typecheck-budget: running tsc --noEmit (takes a few minutes on a cold cache)...')
const tsc = spawnSync(
  process.platform === 'win32' ? 'npx.cmd' : 'npx',
  ['--no-install', 'tsc', '--noEmit', '--pretty', 'false'],
  {
    cwd: frontendRoot,
    encoding: 'utf8',
    maxBuffer: 64 * 1024 * 1024,
    shell: process.platform === 'win32',
  }
)

if (tsc.error) {
  console.error(`typecheck-budget: failed to launch tsc: ${tsc.error.message}`)
  process.exit(1)
}

const output = `${tsc.stdout ?? ''}${tsc.stderr ?? ''}`
// Each error's first line looks like: src/App.tsx(1188,28): error TS7006: ...
// Continuation lines are indented detail and must not be counted.
const errorLines = output.split('\n').filter((line) => /^\S.*\(\d+,\d+\): error TS\d+:/.test(line))
const count = errorLines.length

// tsc exiting non-zero with zero parseable errors means it never checked the
// project (e.g. the historical TS2688 "cannot find type definition file for
// 'node'", or a broken tsconfig). Never treat that as a pass.
if (count === 0 && tsc.status !== 0) {
  console.error('typecheck-budget: tsc failed before checking any files:')
  console.error(output.trim() || `(no output, exit code ${tsc.status})`)
  process.exit(1)
}

if (update) {
  if (count > budget.maxErrors && !force) {
    console.error(
      `typecheck-budget: refusing to RAISE the budget (${budget.maxErrors} -> ${count}). ` +
        'Fix the new errors instead; --force only if a deliberate, reviewed exception.'
    )
    process.exit(1)
  }
  budget.maxErrors = count
  fs.writeFileSync(budgetPath, `${JSON.stringify(budget, null, 2)}\n`)
  console.log(`typecheck-budget: budget updated to ${count}`)
  process.exit(0)
}

if (count > budget.maxErrors) {
  const summary = new Map()
  for (const line of errorLines) {
    const file = line.slice(0, line.indexOf('('))
    summary.set(file, (summary.get(file) ?? 0) + 1)
  }
  console.error(`\n${errorLines.join('\n')}\n`)
  console.error(
    `typecheck-budget: FAIL — ${count} errors, budget is ${budget.maxErrors} ` +
      `(${count - budget.maxErrors} new). The full list is above; your change most ` +
      'likely added errors in the files it touched. Fix them, or if a pre-existing ' +
      'error genuinely moved files, see docs/development/FRONTEND_TYPECHECK_BURNDOWN.md.'
  )
  process.exit(1)
}

if (count < budget.maxErrors) {
  console.log(
    `typecheck-budget: PASS — ${count} errors (budget ${budget.maxErrors}). ` +
      `You fixed ${budget.maxErrors - count}! Ratchet the budget down: ` +
      'run `npm run typecheck:budget -- --update` and commit typecheck-budget.json.'
  )
  process.exit(0)
}

console.log(`typecheck-budget: PASS — ${count} errors, exactly at budget.`)
