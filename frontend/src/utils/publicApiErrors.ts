import { isAxiosError } from 'axios'
import { extractErrorInfo } from './errorHandling'

export type PublicResourceLabel = 'content' | 'agent' | 'skill' | 'job' | 'workflow' | 'page' | 'profile' | 'conversation'

export interface PublicResourceError {
  status?: number
  title: string
  message: string
}

const DEFAULT_NOT_FOUND: Record<PublicResourceLabel, string> = {
  content: "The content you're looking for doesn't exist or isn't publicly available.",
  agent: "The agent you're looking for doesn't exist or isn't publicly listed.",
  skill: "The skill you're looking for doesn't exist or isn't publicly available.",
  job: "The job you're looking for doesn't exist or isn't publicly available.",
  workflow: "The workflow you're looking for doesn't exist or isn't publicly available.",
  page: "The page you're looking for doesn't exist or may have moved.",
  profile: 'This profile is not available or is private.',
  conversation: 'This conversation was not found or sharing has been disabled.',
}

const DEFAULT_NOT_AVAILABLE: Record<PublicResourceLabel, string> = {
  content: 'This content is not available on the public discover surface.',
  agent: 'This agent profile is not available on the public discover surface.',
  skill: 'This skill is not available on the public discover surface.',
  job: 'This job is not available on the public discover surface.',
  workflow: 'This workflow is not available on the public discover surface.',
  page: 'This page is not available.',
  profile: 'This profile is private.',
  conversation: 'You do not have access to this shared conversation.',
}

function readApiDetail(error: unknown): string | undefined {
  if (!isAxiosError(error)) return undefined
  const detail = error.response?.data?.detail
  if (typeof detail === 'string' && detail.trim()) return detail.trim()
  return undefined
}

/**
 * Map a failed public API request to visitor-facing copy for /discover surfaces.
 */
export function getPublicResourceError(
  error: unknown,
  resourceLabel: PublicResourceLabel = 'page',
): PublicResourceError {
  const info = extractErrorInfo(error)
  const status = info.statusCode
  const detail = readApiDetail(error)

  if (status === 404) {
    return {
      status,
      title: 'Not found',
      message: detail || DEFAULT_NOT_FOUND[resourceLabel],
    }
  }

  if (status === 403) {
    return {
      status,
      title: 'Not available',
      message: detail || DEFAULT_NOT_AVAILABLE[resourceLabel],
    }
  }

  if (status === 410) {
    return {
      status,
      title: 'Link expired',
      message: detail || 'This share link has expired.',
    }
  }

  return {
    status,
    title: 'Unable to load',
    message: detail || info.userFriendlyMessage,
  }
}
