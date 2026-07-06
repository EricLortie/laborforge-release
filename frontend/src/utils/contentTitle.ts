/**
 * Shared content-title helpers.
 *
 * Content rows carry a raw `filename` plus an optional editorial
 * `summary.title`. When the summary title is missing — e.g. the
 * deterministic-fallback summaries generated during post-seed audits — public
 * surfaces must NOT fall back to the raw filename (e.g. `the-church-of-earth.md`),
 * which reads as a file path and, being a single long unbroken token, clips off
 * the edge on narrow viewports. Humanize the filename instead.
 */

/** Turn a filename into a human title: drop the extension, separators → spaces, Title Case. */
export function formatFilenameAsTitle(filename: string): string {
  // Remove extension
  const nameWithoutExt = filename.replace(/\.[^/.]+$/, '')
  // Collapse separators to single spaces, BUT keep a single hyphen that sits
  // between two digits intact — otherwise dates / week numbers split apart,
  // turning `daily-report-2026-06-22` into "Daily Report 2026 06 22" instead of
  // the readable "Daily Report 2026-06-22". Trim stray leading/trailing
  // separators too (handles scaffolding names like `----THEME-PREVIEW----`).
  const spaced = nameWithoutExt
    .replace(/[-_]+/g, (sep: string, offset: number, str: string) =>
      sep === '-' && /\d/.test(str[offset - 1] ?? '') && /\d/.test(str[offset + sep.length] ?? '')
        ? '-'
        : ' ',
    )
    .trim()
  // Title-case the first letter of each word
  return spaced.replace(/\b\w/g, (c) => c.toUpperCase())
}

/** Uppercase file extension (e.g. `MD`), or null when there's none. */
export function getFileExtension(filename: string): string | null {
  const match = filename.match(/\.([^/.]+)$/)
  return match ? match[1].toUpperCase() : null
}

/** Common content/asset extensions — used to spot a filename masquerading as a title. */
const FILENAME_EXTENSION_RE =
  /\.(md|markdown|txt|rtf|pdf|docx?|html?|odt|csv|tsv|json|ya?ml|png|jpe?g|gif|webp|svg|mp[34]|wav|mov|webm)$/i

/** True when a string is really a bare filename-with-extension (e.g. `daily-report-2026-06-22.md`). */
export function looksLikeFilename(value: string): boolean {
  return FILENAME_EXTENSION_RE.test(value.trim())
}

/**
 * The title to display for a content item: prefer the editorial summary title,
 * otherwise a humanized filename. Never the raw filename-with-extension.
 *
 * Auto-generated summaries sometimes store the raw filename in `summary.title`
 * (the human title lands in `one_liner` instead). A filename-shaped summary
 * title is therefore NOT editorial — humanize the filename so public surfaces
 * never headline a `*.md` token (honoring this helper's contract regardless of
 * what the summary pipeline wrote).
 */
export function resolveContentTitle(
  summaryTitle: string | null | undefined,
  filename: string,
): string {
  const trimmed = summaryTitle?.trim()
  if (trimmed && !looksLikeFilename(trimmed)) return trimmed
  return formatFilenameAsTitle(filename)
}
