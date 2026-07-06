/**
 * Helpers for the "paste large text → attachment" composer behavior.
 *
 * A big paste is wrapped in a synthetic text/plain File so it flows through the
 * normal attachment pipeline. These helpers keep the naming convention and
 * detection in one place so the composer (which creates the file) and the
 * attachment preview (which offers "Show in text field") agree on what counts
 * as a reversible pasted-text chip.
 */

export const PASTED_TEXT_FILENAME = 'pasted-text.txt'
export const PASTED_CODE_FILENAME = 'pasted-code.txt'

/** A paste taller than this many lines converts to a file regardless of length. */
export const PASTE_AS_FILE_LINE_THRESHOLD = 200

/**
 * Cheap, cosmetic-only code detection — decides the chip label/extension, never
 * whether the paste converts. Getting the guess wrong is harmless.
 */
export function looksLikeCode(text: string): boolean {
  if (/```/.test(text)) return true
  const signals = (
    text.match(/[{}();]|=>|\b(function|const|let|var|import|export|def|class|public|private|return|if|for|while)\b/g) || []
  ).length
  const lines = text.split('\n').length
  return signals > Math.max(8, lines * 0.5)
}

/**
 * Wrap a large pasted string in a synthetic text File so it flows through the
 * same upload → preview → remove → metadata.attachments pipeline as a
 * picked/dropped file — no separate code path, and it lands as a real
 * `chat_attachment` Content row the agent can read.
 */
export function buildPastedTextFile(text: string): File {
  const name = looksLikeCode(text) ? PASTED_CODE_FILENAME : PASTED_TEXT_FILENAME
  return new File([text], name, { type: 'text/plain' })
}

/** True for a synthetic file this module produced (a reversible pasted blob). */
export function isPastedTextFilename(filename: string | undefined): boolean {
  return filename === PASTED_TEXT_FILENAME || filename === PASTED_CODE_FILENAME
}

/** Human label for a pasted-text chip. */
export function pastedTextLabel(filename: string | undefined): string {
  return filename === PASTED_CODE_FILENAME ? 'Pasted code' : 'Pasted text'
}
