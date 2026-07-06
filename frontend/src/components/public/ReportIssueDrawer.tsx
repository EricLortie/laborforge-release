import React, { useCallback, useEffect, useState } from 'react'
import {
  AccordionDetails,
  AccordionSummary,
  Alert,
  Box,
  CircularProgress,
  Drawer,
  IconButton,
  Paper,
  Stack,
  Typography,
} from '@mui/material'
import BugReportIcon from '@mui/icons-material/BugReport'
import CameraAltIcon from '@mui/icons-material/CameraAlt'
import CheckCircleIcon from '@mui/icons-material/CheckCircle'
import ContentCopyIcon from '@mui/icons-material/ContentCopy'
import DeleteIcon from '@mui/icons-material/Delete'
import ExpandMoreIcon from '@mui/icons-material/ExpandMore'
import { useLocation } from 'react-router-dom'

import {
  createPublicConversation,
  getPublicBugIntakeAgent,
  type PublicBugIntakeAgentResponse,
} from '../../api'
import { submitBugReport } from '../../api/bugReport'
import { useOptionalPublicSidebarChat } from '../../contexts/PublicSidebarChatContext'
import { useSession } from '../SessionManager'
import { useBugReportData } from '../debug/useBugReportData'
import { useScreenshotCapture } from '../debug/useScreenshotCapture'
import { GameAccordion, GameButton, GameChip, GameTextField } from '../game'
import { buildPublicBugReportContext } from '../../utils/buildPublicBugReportContext'

export interface ReportIssueDrawerProps {
  open: boolean
  onClose: () => void
}

type DrawerStep = 'form' | 'success'

interface FormState {
  what_happened: string
  expected_behavior: string
  contact_email: string
}

type SubmitStatus = 'idle' | 'submitting' | 'error'

/**
 * Form-first public bug report intake (GameTheme drawer).
 * Always persists via POST /api/public/bug-report; optional Admin chat after submit.
 */
export function ReportIssueDrawer({ open, onClose }: ReportIssueDrawerProps) {
  const location = useLocation()
  const { user } = useSession()
  const bugReportData = useBugReportData()
  const { capture, clearScreenshot, screenshot, isCapturing } = useScreenshotCapture()
  const sidebarChat = useOptionalPublicSidebarChat()

  const [step, setStep] = useState<DrawerStep>('form')
  const [submitStatus, setSubmitStatus] = useState<SubmitStatus>('idle')
  const [error, setError] = useState<string | null>(null)
  const [referenceCode, setReferenceCode] = useState<string | null>(null)
  const [bugReportId, setBugReportId] = useState<number | null>(null)
  const [intake, setIntake] = useState<PublicBugIntakeAgentResponse | null>(null)
  const [chatBusy, setChatBusy] = useState(false)
  const [technicalExpanded, setTechnicalExpanded] = useState(false)
  const [form, setForm] = useState<FormState>({
    what_happened: '',
    expected_behavior: '',
    contact_email: user?.email || '',
  })

  useEffect(() => {
    if (!open) return
    let cancelled = false
    getPublicBugIntakeAgent()
      .then((res) => {
        if (!cancelled) setIntake(res)
      })
      .catch(() => {
        if (!cancelled) setIntake({ enabled: false, chat_available: false })
      })
    return () => {
      cancelled = true
    }
  }, [open])

  const resetState = useCallback(() => {
    setStep('form')
    setSubmitStatus('idle')
    setError(null)
    setReferenceCode(null)
    setBugReportId(null)
    setChatBusy(false)
    setForm({
      what_happened: '',
      expected_behavior: '',
      contact_email: user?.email || '',
    })
    clearScreenshot()
  }, [user?.email, clearScreenshot])

  const handleClose = useCallback(() => {
    onClose()
    setTimeout(resetState, 300)
  }, [onClose, resetState])

  const handleCaptureScreenshot = useCallback(async () => {
    await capture('[data-report-issue-drawer]')
  }, [capture])

  const handleSubmit = useCallback(async () => {
    if (!form.what_happened.trim()) {
      setError('Please describe what happened')
      return
    }

    setSubmitStatus('submitting')
    setError(null)

    try {
      const response = await submitBugReport({
        what_happened: form.what_happened.trim(),
        expected_behavior: form.expected_behavior.trim() || undefined,
        contact_email: form.contact_email.trim() || undefined,
        url: bugReportData.url,
        browser_info: bugReportData.browser_info,
        console_errors: bugReportData.console_errors,
        api_errors: bugReportData.api_errors,
        trace_id: bugReportData.trace_id,
        session_id: bugReportData.session_id,
        screenshot_data: screenshot?.dataUrl,
      })

      setReferenceCode(response.reference_code)
      setBugReportId(response.bug_report_id ?? null)
      setStep('success')
      setSubmitStatus('idle')
    } catch (err: unknown) {
      const ax = err as { response?: { data?: { detail?: string } }; message?: string }
      setError(ax?.response?.data?.detail || ax?.message || 'Failed to submit bug report')
      setSubmitStatus('error')
    }
  }, [form, bugReportData, screenshot])

  const copyReferenceCode = useCallback(async () => {
    if (referenceCode) {
      try {
        await navigator.clipboard.writeText(referenceCode)
      } catch {
        // ignore
      }
    }
  }, [referenceCode])

  const handleTalkToAgent = useCallback(async () => {
    if (!intake?.enabled || !intake.agent_id || intake.chat_available === false) return
    if (chatBusy) return

    setChatBusy(true)
    setError(null)
    try {
      const pagePath = location.pathname + (location.search || '')
      const payload = buildPublicBugReportContext({
        pagePath,
        bugReportId: bugReportId ?? undefined,
        whatHappened: form.what_happened,
        expectedBehavior: form.expected_behavior,
      })
      const resp = await createPublicConversation(intake.agent_id, payload as Parameters<typeof createPublicConversation>[1])
      const data: { conversation_id?: number } = (resp as { data?: { conversation_id?: number } }).data ?? (resp as { conversation_id?: number })

      if (!sidebarChat) {
        console.warn('ReportIssueDrawer: no PublicSidebarChatProvider')
        return
      }

      sidebarChat.openChat({
        agentId: intake.agent_id,
        agentName: intake.agent_name || 'Bug intake',
        agentSlug: intake.agent_slug,
        agentAvatarUrl: intake.agent_avatar_url || null,
        chatEcosystemId: intake.ecosystem_id ?? null,
        chatEcosystemSlug: intake.ecosystem_slug ?? null,
        conversationId: data?.conversation_id ?? null,
      })
      handleClose()
    } catch (err: unknown) {
      const ax = err as { response?: { data?: { detail?: string } }; message?: string }
      setError(ax?.response?.data?.detail || ax?.message || 'Could not start intake chat')
    } finally {
      setChatBusy(false)
    }
  }, [
    intake,
    chatBusy,
    location.pathname,
    location.search,
    bugReportId,
    form.what_happened,
    form.expected_behavior,
    sidebarChat,
    handleClose,
  ])

  const showChatCta =
    Boolean(intake?.enabled && intake?.agent_id && intake?.chat_available !== false)

  return (
    <Drawer
      anchor="right"
      open={open}
      onClose={handleClose}
      PaperProps={{
        sx: {
          width: { xs: '100vw', sm: 420 },
          bgcolor: 'var(--game-surface-dark, #0d1117)',
          color: 'var(--game-text-primary, #fff)',
        },
        'data-report-issue-drawer': true,
      }}
    >
      <Box sx={{ p: 2, display: 'flex', flexDirection: 'column', height: '100%' }}>
        <Stack direction="row" alignItems="center" justifyContent="space-between" mb={2}>
          <Stack direction="row" alignItems="center" spacing={1}>
            <BugReportIcon sx={{ color: 'var(--game-primary)' }} />
            <Box>
              <Typography variant="h6" sx={{ fontWeight: 600 }}>
                Report an issue
              </Typography>
              <Typography variant="body2" sx={{ color: 'var(--game-text-secondary, rgba(255,255,255,0.65))' }}>
                Help us improve the platform
              </Typography>
            </Box>
          </Stack>
          <GameButton variant="ghost" size="sm" onClick={handleClose}>
            Close
          </GameButton>
        </Stack>

        {step === 'success' && referenceCode && (
          <Box
            sx={{
              flex: 1,
              display: 'flex',
              flexDirection: 'column',
              alignItems: 'center',
              justifyContent: 'center',
              gap: 2,
            }}
          >
            <CheckCircleIcon sx={{ fontSize: 56, color: 'var(--game-success, #4caf50)' }} />
            <Typography variant="h6">Report received</Typography>
            <Typography
              variant="body2"
              textAlign="center"
              sx={{ color: 'var(--game-text-secondary, rgba(255,255,255,0.65))', maxWidth: 320 }}
            >
              Your report was saved. Keep this reference code to check status later.
            </Typography>
            <Paper
              variant="outlined"
              sx={{
                p: 2,
                display: 'flex',
                alignItems: 'center',
                gap: 1,
                borderColor: 'color-mix(in srgb, var(--game-primary) 40%, transparent)',
                bgcolor: 'color-mix(in srgb, var(--game-primary) 8%, transparent)',
              }}
            >
              <Typography variant="body2" fontWeight={600}>
                Reference
              </Typography>
              <GameChip label={referenceCode} color="primary" />
              <IconButton size="small" onClick={copyReferenceCode} aria-label="Copy reference code">
                <ContentCopyIcon fontSize="small" />
              </IconButton>
            </Paper>

            {error && (
              <Alert severity="error" onClose={() => setError(null)} sx={{ width: '100%' }}>
                {error}
              </Alert>
            )}

            <Stack spacing={1.5} sx={{ width: '100%', mt: 1 }}>
              {showChatCta && (
                <GameButton
                  variant="primary"
                  fullWidth
                  onClick={handleTalkToAgent}
                  disabled={chatBusy}
                >
                  {chatBusy ? (
                    <CircularProgress size={18} color="inherit" />
                  ) : (
                    'Talk to intake agent'
                  )}
                </GameButton>
              )}
              {!showChatCta && intake?.enabled && intake?.chat_available === false && (
                <Alert severity="info" sx={{ width: '100%' }}>
                  Live chat intake is temporarily unavailable. Your report was saved and will be
                  reviewed asynchronously.
                </Alert>
              )}
              <GameButton variant="outline" fullWidth onClick={handleClose}>
                Done
              </GameButton>
            </Stack>
          </Box>
        )}

        {step === 'form' && (
          <Box sx={{ flex: 1, display: 'flex', flexDirection: 'column', gap: 2, overflow: 'auto' }}>
            {error && (
              <Alert severity="error" onClose={() => setError(null)}>
                {error}
              </Alert>
            )}

            <GameTextField
              label="What happened?"
              placeholder="Describe the issue you encountered..."
              multiline
              rows={4}
              required
              fullWidth
              value={form.what_happened}
              onChange={(e) => setForm({ ...form, what_happened: e.target.value })}
              disabled={submitStatus === 'submitting'}
            />

            <GameTextField
              label="What did you expect?"
              placeholder="Optional — what should have happened instead?"
              multiline
              rows={2}
              fullWidth
              value={form.expected_behavior}
              onChange={(e) => setForm({ ...form, expected_behavior: e.target.value })}
              disabled={submitStatus === 'submitting'}
            />

            {!user && (
              <GameTextField
                label="Contact email (optional)"
                placeholder="your@email.com"
                type="email"
                fullWidth
                value={form.contact_email}
                onChange={(e) => setForm({ ...form, contact_email: e.target.value })}
                disabled={submitStatus === 'submitting'}
                helperText="We may reach out for more details"
              />
            )}

            <Box>
              <Typography variant="subtitle2" gutterBottom>
                Screenshot (optional)
              </Typography>
              {!screenshot ? (
                <GameButton
                  variant="outline"
                  size="sm"
                  onClick={handleCaptureScreenshot}
                  disabled={isCapturing || submitStatus === 'submitting'}
                >
                  {isCapturing ? (
                    <CircularProgress size={16} />
                  ) : (
                    <>
                      <CameraAltIcon sx={{ fontSize: 16, mr: 0.5 }} />
                      Capture screenshot
                    </>
                  )}
                </GameButton>
              ) : (
                <Paper variant="outlined" sx={{ p: 1, position: 'relative' }}>
                  <img
                    src={screenshot.dataUrl}
                    alt="Screenshot preview"
                    style={{
                      width: '100%',
                      maxHeight: 150,
                      objectFit: 'contain',
                      borderRadius: 4,
                    }}
                  />
                  <IconButton
                    size="small"
                    onClick={clearScreenshot}
                    sx={{ position: 'absolute', top: 4, right: 4, bgcolor: 'background.paper' }}
                  >
                    <DeleteIcon fontSize="small" />
                  </IconButton>
                </Paper>
              )}
            </Box>

            <GameAccordion
              compat
              expanded={technicalExpanded}
              onChange={(_, expanded) => setTechnicalExpanded(expanded)}
              variant="outlined"
            >
              <AccordionSummary expandIcon={<ExpandMoreIcon />}>
                <Typography variant="body2">Technical information (auto-captured)</Typography>
              </AccordionSummary>
              <AccordionDetails>
                <Stack spacing={1}>
                  <Box>
                    <Typography variant="caption" color="text.secondary">
                      Page
                    </Typography>
                    <Typography variant="body2" sx={{ wordBreak: 'break-all' }}>
                      {bugReportData.url}
                    </Typography>
                  </Box>
                  <Box>
                    <Typography variant="caption" color="text.secondary">
                      Viewport
                    </Typography>
                    <Typography variant="body2">
                      {bugReportData.browser_info.viewport.width} x{' '}
                      {bugReportData.browser_info.viewport.height}
                    </Typography>
                  </Box>
                  {bugReportData.api_errors.length > 0 && (
                    <Typography variant="body2">
                      {bugReportData.api_errors.length} recent API errors captured
                    </Typography>
                  )}
                  {bugReportData.console_errors.length > 0 && (
                    <Typography variant="body2">
                      {bugReportData.console_errors.length} console errors captured
                    </Typography>
                  )}
                </Stack>
              </AccordionDetails>
            </GameAccordion>

            <Box sx={{ mt: 'auto', pt: 2 }}>
              <GameButton
                variant="primary"
                fullWidth
                size="lg"
                onClick={handleSubmit}
                disabled={submitStatus === 'submitting' || !form.what_happened.trim()}
              >
                {submitStatus === 'submitting' ? (
                  <CircularProgress size={18} color="inherit" />
                ) : (
                  'Submit report'
                )}
              </GameButton>
            </Box>
          </Box>
        )}
      </Box>
    </Drawer>
  )
}

export default ReportIssueDrawer
