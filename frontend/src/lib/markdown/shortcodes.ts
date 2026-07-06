/**
 * Shortcode parser — TypeScript mirror of
 * `modules/services/component_shortcodes/parser.py`.
 *
 * Same grammar, same fail-soft semantics. Kept in lock-step so the
 * `validate_component_markup` MCP tool and the frontend renderer agree
 * on every edge case. If you change one, change both.
 */

export type AttrValue = string | true

export interface Shortcode {
  type: 'shortcode'
  tag: string
  attrs: Record<string, AttrValue>
  children: Array<Shortcode | TextNode>
  selfClosing: boolean
  start: number
  end: number
}

export interface TextNode {
  type: 'text'
  value: string
}

export type Node = Shortcode | TextNode

export interface ValidationResult {
  valid: boolean
  shortcodesFound: Array<{ tag: string; attrs: Record<string, AttrValue> }>
  unknownTags: string[]
  errors: string[]
}

const NAME_RE_SRC = '[a-z][a-z0-9_-]*'

// Match `[/?name attrs?]` where attrs is anything not containing `]`
// or `[`. The DOTALL flag (s) lets attrs span newlines.
const TOKEN_RE = new RegExp(
  `\\[(/)?(${NAME_RE_SRC})([^\\]\\[]*?)\\s*(/)?\\]`,
  'gs',
)

const ATTR_RE =
  /([a-z][a-z0-9_-]*)(?:\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s\]'"]+)))?/g

function parseAttrs(raw: string): Record<string, AttrValue> {
  const out: Record<string, AttrValue> = {}
  ATTR_RE.lastIndex = 0
  for (let m = ATTR_RE.exec(raw); m !== null; m = ATTR_RE.exec(raw)) {
    const key = m[1]
    const dq = m[2]
    const sq = m[3]
    const bare = m[4]
    if (dq !== undefined) {
      out[key] = dq
    } else if (sq !== undefined) {
      out[key] = sq
    } else if (bare !== undefined) {
      out[key] = bare
    } else {
      out[key] = true
    }
  }
  return out
}

function isMarkdownLinkRef(
  text: string,
  endPos: number,
  attrsRaw: string,
  selfClose: boolean,
): boolean {
  if (attrsRaw.trim() || selfClose) {
    return false
  }
  return endPos < text.length && text.charAt(endPos) === '('
}

interface Token {
  kind: 'text' | 'open' | 'close'
  start: number
  end: number
  text?: string
  tag?: string
  attrs?: Record<string, AttrValue>
  selfClosing?: boolean
}

function tokenize(text: string): Token[] {
  const tokens: Token[] = []
  let cursor = 0
  TOKEN_RE.lastIndex = 0
  for (let m = TOKEN_RE.exec(text); m !== null; m = TOKEN_RE.exec(text)) {
    const closing = m[1] === '/'
    const tag = m[2]
    const attrsRaw = m[3] ?? ''
    const selfClose = m[4] === '/'
    if (!closing && isMarkdownLinkRef(text, m.index + m[0].length, attrsRaw, selfClose)) {
      continue
    }
    if (cursor < m.index) {
      tokens.push({ kind: 'text', start: cursor, end: m.index, text: text.slice(cursor, m.index) })
    }
    if (closing) {
      tokens.push({ kind: 'close', start: m.index, end: m.index + m[0].length, tag })
    } else {
      tokens.push({
        kind: 'open',
        start: m.index,
        end: m.index + m[0].length,
        tag,
        attrs: parseAttrs(attrsRaw),
        selfClosing: selfClose,
      })
    }
    cursor = m.index + m[0].length
  }
  if (cursor < text.length) {
    tokens.push({ kind: 'text', start: cursor, end: text.length, text: text.slice(cursor) })
  }
  return tokens
}

interface Frame {
  node: Shortcode | null
  children: Node[]
}

function buildTree(tokens: Token[]): { root: Node[]; errors: string[] } {
  const errors: string[] = []
  const root: Node[] = []
  const stack: Frame[] = [{ node: null, children: root }]

  for (const tok of tokens) {
    const current = stack[stack.length - 1]
    if (tok.kind === 'text') {
      current.children.push({ type: 'text', value: tok.text! })
    } else if (tok.kind === 'open') {
      const node: Shortcode = {
        type: 'shortcode',
        tag: tok.tag!,
        attrs: tok.attrs ?? {},
        children: [],
        selfClosing: !!tok.selfClosing,
        start: tok.start,
        end: tok.end,
      }
      current.children.push(node)
      if (!node.selfClosing) {
        stack.push({ node, children: node.children })
      }
    } else {
      // close
      let matchDepth: number | null = null
      for (let depth = stack.length - 1; depth > 0; depth--) {
        const frameNode = stack[depth].node
        if (frameNode && frameNode.tag === tok.tag) {
          matchDepth = depth
          break
        }
      }
      if (matchDepth === null) {
        errors.push(`stray close tag [/${tok.tag}] at offset ${tok.start}`)
        continue
      }
      while (stack.length - 1 > matchDepth) {
        const orphan = stack.pop()!.node
        if (orphan) {
          errors.push(
            `unclosed [${orphan.tag}] at offset ${orphan.start} — ` +
              `auto-closed by [/${tok.tag}] at offset ${tok.start}`,
          )
        }
      }
      const closed = stack.pop()!.node
      if (closed) {
        closed.end = tok.end
      }
    }
  }

  while (stack.length > 1) {
    const orphan = stack.pop()!.node
    if (orphan) {
      errors.push(`unclosed [${orphan.tag}] at offset ${orphan.start}`)
    }
  }

  return { root, errors }
}

export function parse(text: string): Node[] {
  if (!text) {
    return []
  }
  return buildTree(tokenize(text)).root
}

function* walk(nodes: Node[]): Generator<Shortcode> {
  for (const node of nodes) {
    if (node.type === 'shortcode') {
      yield node
      yield* walk(node.children)
    }
  }
}

export function validate(text: string, knownTags: Iterable<string>): ValidationResult {
  if (!text) {
    return { valid: true, shortcodesFound: [], unknownTags: [], errors: [] }
  }
  const { root, errors } = buildTree(tokenize(text))
  const known = new Set(knownTags)
  const found: ValidationResult['shortcodesFound'] = []
  const unknown: string[] = []
  const seen = new Set<string>()
  for (const node of walk(root)) {
    found.push({ tag: node.tag, attrs: { ...node.attrs } })
    if (!known.has(node.tag) && !seen.has(node.tag)) {
      unknown.push(node.tag)
      seen.add(node.tag)
    }
  }
  return {
    valid: errors.length === 0 && unknown.length === 0,
    shortcodesFound: found,
    unknownTags: unknown,
    errors,
  }
}

/**
 * True iff `text` definitely contains at least one shortcode token.
 *
 * Used by the renderer as a fast gate — if the answer is `false`, the
 * shortcode parser doesn't have to run on every chat message.
 */
export function hasShortcodes(text: string): boolean {
  return /\[\/?[a-z][a-z0-9_-]*(?:\s[^\]]*)?\/?\]/.test(text)
}
