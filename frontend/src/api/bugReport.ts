import { api } from './index'
/**
 * Bug Report API client
 */



export interface BugReportSubmission {
  what_happened: string
  expected_behavior?: string
  contact_email?: string
  url?: string
  browser_info?: Record<string, any>
  console_errors?: Array<Record<string, any>>
  api_errors?: Array<Record<string, any>>
  trace_id?: string
  session_id?: string
  screenshot_data?: string // Base64-encoded image
}

export interface BugReportResponse {
  success: boolean
  reference_code: string
  bug_report_id?: number
  message: string
}

export interface BugReportStatusResponse {
  reference_code: string
  status: 'new' | 'triaged' | 'in_progress' | 'resolved' | 'closed'
  category?: string
  severity?: string
  created_at: string
  processed_at?: string
  agent_summary?: string
  resolution_notes?: string
}

/**
 * Submit a bug report
 */
export async function submitBugReport(
  data: BugReportSubmission
): Promise<BugReportResponse> {
  const response = await api.post<BugReportResponse>('/api/public/bug-report', data)
  return response.data
}

/**
 * Get the status of a bug report by reference code
 */
export async function getBugReportStatus(
  referenceCode: string
): Promise<BugReportStatusResponse> {
  const response = await api.get<BugReportStatusResponse>(
    `/api/public/bug-report/${referenceCode}`
  )
  return response.data
}
