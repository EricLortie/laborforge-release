interface EcosystemContext {
  id?: number | null
  name?: string | null
}

interface NotificationLike {
  ecosystem_id?: number | null
  data?: Record<string, any>
}

function asNonEmptyString(value: unknown): string | null {
  if (typeof value !== 'string') return null
  const trimmed = value.trim()
  return trimmed.length > 0 ? trimmed : null
}

export function resolveNotificationEcosystemLabel(
  notification: NotificationLike,
  currentEcosystem?: EcosystemContext
): string | null {
  const data = notification.data || {}
  const context = data.context || {}

  const hintedName =
    asNonEmptyString(data.ecosystem_name) ||
    asNonEmptyString(context.ecosystem_name) ||
    asNonEmptyString(context.ecosystem_display_name)

  if (hintedName) {
    return hintedName
  }

  if (
    notification.ecosystem_id &&
    currentEcosystem?.id &&
    notification.ecosystem_id === currentEcosystem.id
  ) {
    return asNonEmptyString(currentEcosystem.name) || null
  }

  return null
}

export function normalizeNotificationTitle(title: string, ecosystemLabel?: string | null): string {
  if (!ecosystemLabel) return title
  return title
    .replace(/^Ecosystem Disabled:\s*.+$/i, `Ecosystem Disabled: ${ecosystemLabel}`)
    .replace(/^Ecosystem Degraded:\s*.+$/i, `Ecosystem Degraded: ${ecosystemLabel}`)
}

export function normalizeNotificationMessage(message: string, ecosystemLabel?: string | null): string {
  if (!ecosystemLabel) return message
  return message.replace(
    /Ecosystem\s+['"][^'"]+['"]\s+(has been disabled|is degraded)/i,
    `Ecosystem '${ecosystemLabel}' $1`
  )
}
