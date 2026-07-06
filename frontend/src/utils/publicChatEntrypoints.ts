
export type PublicChatContextPayload = {
  source?: string
  source_url?: string
  source_component?: string
  source_description?: string
  origin?: string
  extra?: Record<string, unknown>
}

function base64UrlEncode(input: string): string {
  // Browser-safe base64url encoding
  const b64 = btoa(unescape(encodeURIComponent(input)))
  return b64.replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/g, '')
}

function base64UrlDecode(input: string): string {
  const b64 = input.replace(/-/g, '+').replace(/_/g, '/')
  const pad = b64.length % 4 === 0 ? '' : '='.repeat(4 - (b64.length % 4))
  const str = atob(b64 + pad)
  return decodeURIComponent(escape(str))
}

export function encodePublicChatContext(payload: PublicChatContextPayload): string {
  const json = JSON.stringify(payload ?? {})
  return base64UrlEncode(json)
}

export function decodePublicChatContext(encoded: string | null): PublicChatContextPayload | null {
  if (!encoded) return null
  // Hard cap to avoid gigantic URLs / abuse.
  if (encoded.length > 4000) return null
  try {
    const json = base64UrlDecode(encoded)
    const parsed = JSON.parse(json)
    if (!parsed || typeof parsed !== 'object') return null
    return parsed as PublicChatContextPayload
  } catch {
    return null
  }
}

export function buildPublicChatUrl(agentSlug: string, ctx?: PublicChatContextPayload): string {
  if (!ctx) return `/discover/agents/${agentSlug}`
  const encoded = encodePublicChatContext(ctx)
  return `/discover/agents/${agentSlug}?ctx=${encodeURIComponent(encoded)}`
}


