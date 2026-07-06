/**
 * Walk a parsed shortcode tree and produce React nodes.
 *
 * The caller supplies a `renderMarkdown` callback that converts plain
 * text segments back into rendered markdown (so prose inside
 * `[card]…[/card]` still gets bold, links, etc.). This lets the
 * existing MarkdownRenderer stay the canonical text renderer — we just
 * intercept the shortcode skeleton.
 */

import React from 'react'

import { SHORTCODE_REGISTRY } from './shortcodeRegistry'
import type { Node, Shortcode } from './shortcodes'

export interface RenderOptions {
  /** Convert a plain-text segment into a rendered React subtree. */
  renderMarkdown: (text: string, contextKey: string) => React.ReactNode
}

/**
 * Render a parsed forest into React nodes. Unknown tags degrade to
 * plaintext (rendered as their source-form text so the message still
 * makes sense).
 */
export function renderShortcodeTree(nodes: Node[], opts: RenderOptions): React.ReactNode {
  return nodes.map((node, idx) => renderNode(node, opts, String(idx)))
}

function renderNode(node: Node, opts: RenderOptions, key: string): React.ReactNode {
  if (node.type === 'text') {
    return (
      <React.Fragment key={key}>{opts.renderMarkdown(node.value, key)}</React.Fragment>
    )
  }
  return renderShortcodeNode(node, opts, key)
}

function renderShortcodeNode(node: Shortcode, opts: RenderOptions, key: string): React.ReactNode {
  const binding = SHORTCODE_REGISTRY.get(node.tag)
  if (!binding) {
    // Fail soft: emit the source form as text so the message stays
    // readable when an agent hallucinates a tag.
    return <React.Fragment key={key}>{reconstructSource(node, opts)}</React.Fragment>
  }
  // Pre-render children once so binders that just need a React subtree
  // can splat them, and binders that route by tag have access to the
  // parsed metadata.
  const renderedChildren = node.children.map((child, idx) =>
    renderNode(child, opts, `${key}.${idx}`),
  )
  const rawChildren = node.children.map((child, idx) => {
    if (child.type === 'text') {
      return { type: 'text' as const, value: child.value }
    }
    return {
      type: 'shortcode' as const,
      tag: child.tag,
      attrs: child.attrs,
      rendered: renderShortcodeNode(child, opts, `${key}.${idx}.r`),
    }
  })
  return binding.render({
    attrs: node.attrs,
    children: <>{renderedChildren}</>,
    rawChildren,
    key,
  })
}

function reconstructSource(node: Shortcode, opts: RenderOptions): React.ReactNode {
  const attrStr = Object.entries(node.attrs)
    .map(([k, v]) => (v === true ? k : `${k}="${String(v)}"`))
    .join(' ')
  const open = `[${node.tag}${attrStr ? ` ${attrStr}` : ''}${node.selfClosing ? ' /' : ''}]`
  if (node.selfClosing) {
    return open
  }
  const close = `[/${node.tag}]`
  const inner = renderShortcodeTree(node.children, opts)
  return (
    <>
      {open}
      {inner}
      {close}
    </>
  )
}
