/**
 * Lightweight markdown → plain text for card excerpts and previews.
 *
 * NOT a full parser. It strips the inline/block markers that otherwise leak into
 * one-line previews (bold/italic/strikethrough, headings, blockquotes, list
 * bullets, inline/fenced code, link & image syntax) and collapses whitespace to
 * single spaces. Use for short previews — never for rendering document bodies.
 *
 * Underscores are intentionally left alone: in excerpts they are far more often
 * identifiers (`agent_memories`) than markdown italics, so stripping them would
 * corrupt more text than it cleans.
 */
export function stripMarkdownToText(input: string | null | undefined): string {
  if (!input) return ''
  let text = input
  // Fenced code blocks → drop entirely; inline code → keep inner text.
  text = text.replace(/```[\s\S]*?```/g, ' ')
  text = text.replace(/`([^`]+)`/g, '$1')
  // Images ![alt](url) → alt; links [text](url) → text.
  text = text.replace(/!\[([^\]]*)\]\([^)]*\)/g, '$1')
  text = text.replace(/\[([^\]]+)\]\([^)]*\)/g, '$1')
  // Emphasis / strikethrough markers (asterisks + tildes only; see note above).
  text = text.replace(/\*{1,3}/g, '')
  text = text.replace(/~~/g, '')
  // Per-line leaders: heading hashes, blockquotes, ordered/unordered bullets.
  text = text.replace(/^[ \t]*#{1,6}[ \t]+/gm, '')
  text = text.replace(/^[ \t]*>[ \t]?/gm, '')
  text = text.replace(/^[ \t]*[-+][ \t]+/gm, '')
  text = text.replace(/^[ \t]*\d+\.[ \t]+/gm, '')
  // Collapse all whitespace (including newlines) to single spaces.
  return text.replace(/\s+/g, ' ').trim()
}
