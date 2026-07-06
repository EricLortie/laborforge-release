import { describe, it, expect } from 'vitest'
import {
  buildPastedTextFile,
  isPastedTextFilename,
  looksLikeCode,
  pastedTextLabel,
  PASTED_CODE_FILENAME,
  PASTED_TEXT_FILENAME,
} from '../pastedText'

describe('pastedText', () => {
  it('wraps a prose paste as pasted-text.txt (text/plain)', () => {
    const f = buildPastedTextFile('just some prose without any code in it at all')
    expect(f.name).toBe(PASTED_TEXT_FILENAME)
    expect(f.type).toBe('text/plain')
  })

  it('labels a code paste as pasted-code.txt', () => {
    const code = 'function foo() { const x = 1; return x }\nimport y from "z"\nclass A {}'
    expect(buildPastedTextFile(code).name).toBe(PASTED_CODE_FILENAME)
  })

  it('treats fenced blocks as code', () => {
    expect(looksLikeCode('```\nanything\n```')).toBe(true)
  })

  it('recognizes only the synthetic pasted filenames', () => {
    expect(isPastedTextFilename(PASTED_TEXT_FILENAME)).toBe(true)
    expect(isPastedTextFilename(PASTED_CODE_FILENAME)).toBe(true)
    expect(isPastedTextFilename('report.pdf')).toBe(false)
    expect(isPastedTextFilename(undefined)).toBe(false)
  })

  it('maps filenames to human labels', () => {
    expect(pastedTextLabel(PASTED_CODE_FILENAME)).toBe('Pasted code')
    expect(pastedTextLabel(PASTED_TEXT_FILENAME)).toBe('Pasted text')
  })
})
