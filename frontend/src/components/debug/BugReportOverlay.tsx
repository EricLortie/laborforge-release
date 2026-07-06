import React, { useCallback, useState } from 'react'
import BugReportIcon from '@mui/icons-material/BugReport'
import CameraAltIcon from '@mui/icons-material/CameraAlt'
import CheckCircleIcon from '@mui/icons-material/CheckCircle'
import ContentCopyIcon from '@mui/icons-material/ContentCopy'
import DeleteIcon from '@mui/icons-material/Delete'
import ExpandMoreIcon from '@mui/icons-material/ExpandMore'
import {
  AccordionDetails,
  AccordionSummary,
  Alert,
  Box,
  Button,
  CircularProgress,
  Drawer,
  IconButton,
  Paper,
  Stack,
  TextField,
  Typography
} from '@mui/material'
import { submitBugReport } from '../../api/bugReport'
import { useSession } from '../SessionManager'
import { useBugReportData } from './useBugReportData'
import { useScreenshotCapture } from './useScreenshotCapture'
import { GameAccordion, GameChip, GameTooltip } from '../game'
/**
 * BugReportOverlay - Bug report form for all users
 *
 * Provides a user-friendly form for submitting bug reports with
 * automatic capture of browser info, console errors, and API errors.
 */

interface FormState {
  what_happened: string
  expected_behavior: string
  contact_email: string
}

type SubmissionStatus = 'idle' | 'submitting' | 'success' | 'error'

export function BugReportOverlay() {
  const { user } = useSession()
  const bugReportData = useBugReportData()
  const { capture, clearScreenshot, screenshot, isCapturing } = useScreenshotCapture()

  const [isOpen, setIsOpen] = useState(false)
  const [status, setStatus] = useState<SubmissionStatus>('idle')
  const [referenceCode, setReferenceCode] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [technicalExpanded, setTechnicalExpanded] = useState(false)
  const [form, setForm] = useState<FormState>({
    what_happened: '',
    expected_behavior: '',
    contact_email: user?.email || '',
  })

  const handleOpen = useCallback(() => {
    setIsOpen(true)
    setStatus('idle')
    setReferenceCode(null)
    setError(null)
  }, [])

  const handleClose = useCallback(() => {
    setIsOpen(false)
    // Reset form after close animation
    setTimeout(() => {
      setForm({
        what_happened: '',
        expected_behavior: '',
        contact_email: user?.email || '',
      })
      clearScreenshot()
      setStatus('idle')
    }, 300)
  }, [user?.email, clearScreenshot])

  const handleCaptureScreenshot = useCallback(async () => {
    // Hide the drawer before capturing
    await capture('[data-bug-report-overlay]')
  }, [capture])

  const handleSubmit = useCallback(async () => {
    if (!form.what_happened.trim()) {
      setError('Please describe what happened')
      return
    }

    setStatus('submitting')
    setError(null)

    try {
      const response = await submitBugReport({
        what_happened: form.what_happened,
        expected_behavior: form.expected_behavior || undefined,
        contact_email: form.contact_email || undefined,
        url: bugReportData.url,
        browser_info: bugReportData.browser_info,
        console_errors: bugReportData.console_errors,
        api_errors: bugReportData.api_errors,
        trace_id: bugReportData.trace_id,
        session_id: bugReportData.session_id,
        screenshot_data: screenshot?.dataUrl,
      })

      setReferenceCode(response.reference_code)
      setStatus('success')
    } catch (err: any) {
      setError(err?.response?.data?.detail || err?.message || 'Failed to submit bug report')
      setStatus('error')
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

  return (
    <>
      {/* Bottom bar - non-floating, at the very bottom of the page */}
      <Box
        sx={{
          position: 'fixed',
          left: 0,
          right: 0,
          bottom: 0,
          zIndex: 1100,
          bgcolor: 'rgba(0, 0, 0, 0.6)',
          backdropFilter: 'blur(4px)',
          borderTop: '1px solid rgba(255, 255, 255, 0.1)',
          py: 0.5,
          px: 2,
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'center',
          gap: 2,
        }}
      >
        <Button
          onClick={handleOpen}
          size="small"
          startIcon={<BugReportIcon sx={{ fontSize: 16 }} />}
          sx={{
            color: 'rgba(255, 255, 255, 0.6)',
            fontSize: '0.75rem',
            textTransform: 'none',
            '&:hover': {
              color: 'rgba(255, 255, 255, 0.9)',
              bgcolor: 'rgba(255, 255, 255, 0.1)',
            },
          }}
        >
          Report Bug
        </Button>
        <Typography
          variant="caption"
          sx={{ color: 'rgba(255, 255, 255, 0.3)', fontSize: '0.7rem' }}
        >
          {import.meta.env.DEV ? 'Development Mode' : `v${import.meta.env.VITE_APP_VERSION || '0.1.0'}`}
        </Typography>
      </Box>

      <Drawer
        anchor="right"
        open={isOpen}
        onClose={handleClose}
        PaperProps={{
          sx: { width: { xs: '100vw', sm: 420 } },
          'data-bug-report-overlay': true,
        }}
      >
        <Box sx={{ p: 2, display: 'flex', flexDirection: 'column', height: '100%' }}>
          {/* Header */}
          <Stack direction="row" alignItems="center" justifyContent="space-between" mb={2}>
            <Box>
              <Typography variant="h6">Report a Bug</Typography>
              <Typography variant="body2" color="text.secondary">
                Help us improve by reporting issues
              </Typography>
            </Box>
            <Button onClick={handleClose} variant="outlined" size="small">
              Close
            </Button>
          </Stack>

          {/* Success state */}
          {status === 'success' && referenceCode && (
            <Box sx={{ flex: 1, display: 'flex', flexDirection: 'column', alignItems: 'center', justifyContent: 'center', gap: 2 }}>
              <CheckCircleIcon sx={{ fontSize: 64, color: 'success.main' }} />
              <Typography variant="h6">Thank you!</Typography>
              <Typography variant="body2" color="text.secondary" textAlign="center">
                Your bug report has been submitted.
              </Typography>
              <Paper
                variant="outlined"
                sx={{
                  p: 2,
                  display: 'flex',
                  alignItems: 'center',
                  gap: 1,
                  bgcolor: 'background.default',
                }}
              >
                <Typography variant="body1" fontWeight="medium">
                  Reference Code:
                </Typography>
                <GameChip label={referenceCode} color="primary" />
                <IconButton size="small" onClick={copyReferenceCode}>
                  <ContentCopyIcon fontSize="small" />
                </IconButton>
              </Paper>
              <Typography variant="caption" color="text.secondary">
                Save this code to check on your report status
              </Typography>
              <Button variant="contained" onClick={handleClose} sx={{ mt: 2 }}>
                Done
              </Button>
            </Box>
          )}

          {/* Form state */}
          {status !== 'success' && (
            <Box sx={{ flex: 1, display: 'flex', flexDirection: 'column', gap: 2, overflow: 'auto' }}>
              {/* Error alert */}
              {error && (
                <Alert severity="error" onClose={() => setError(null)}>
                  {error}
                </Alert>
              )}

              {/* What happened - required */}
              <TextField
                label="What happened?"
                placeholder="Describe the issue you encountered..."
                multiline
                rows={4}
                required
                fullWidth
                value={form.what_happened}
                onChange={(e) => setForm({ ...form, what_happened: e.target.value })}
                disabled={status === 'submitting'}
              />

              {/* Expected behavior - optional */}
              <TextField
                label="What did you expect?"
                placeholder="Describe what you expected to happen..."
                multiline
                rows={2}
                fullWidth
                value={form.expected_behavior}
                onChange={(e) => setForm({ ...form, expected_behavior: e.target.value })}
                disabled={status === 'submitting'}
              />

              {/* Contact email - optional if not logged in */}
              {!user && (
                <TextField
                  label="Contact email (optional)"
                  placeholder="your@email.com"
                  type="email"
                  fullWidth
                  value={form.contact_email}
                  onChange={(e) => setForm({ ...form, contact_email: e.target.value })}
                  disabled={status === 'submitting'}
                  helperText="We may reach out for more details"
                />
              )}

              {/* Screenshot capture */}
              <Box>
                <Typography variant="subtitle2" gutterBottom>
                  Screenshot (optional)
                </Typography>
                {!screenshot ? (
                  <Button
                    variant="outlined"
                    startIcon={isCapturing ? <CircularProgress size={16} /> : <CameraAltIcon />}
                    onClick={handleCaptureScreenshot}
                    disabled={isCapturing || status === 'submitting'}
                  >
                    {isCapturing ? 'Capturing...' : 'Capture screenshot'}
                  </Button>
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

              {/* Technical info accordion */}
              <GameAccordion compat
                expanded={technicalExpanded}
                onChange={(_, expanded) => setTechnicalExpanded(expanded)}
                variant="outlined"
                sx={{ bgcolor: 'background.default' }}
              >
                <AccordionSummary expandIcon={<ExpandMoreIcon />}>
                  <Typography variant="body2">Technical information (auto-captured)</Typography>
                </AccordionSummary>
                <AccordionDetails>
                  <Stack spacing={1}>
                    <Box>
                      <Typography variant="caption" color="text.secondary">
                        Current URL
                      </Typography>
                      <Typography variant="body2" sx={{ wordBreak: 'break-all' }}>
                        {bugReportData.url}
                      </Typography>
                    </Box>

                    <Box>
                      <Typography variant="caption" color="text.secondary">
                        Browser
                      </Typography>
                      <Typography variant="body2">
                        {bugReportData.browser_info.userAgent.substring(0, 80)}...
                      </Typography>
                    </Box>

                    <Box>
                      <Typography variant="caption" color="text.secondary">
                        Viewport
                      </Typography>
                      <Typography variant="body2">
                        {bugReportData.browser_info.viewport.width} x {bugReportData.browser_info.viewport.height}
                      </Typography>
                    </Box>

                    {bugReportData.api_errors.length > 0 && (
                      <Box>
                        <Typography variant="caption" color="text.secondary">
                          Recent API errors
                        </Typography>
                        <Typography variant="body2">{bugReportData.api_errors.length} captured</Typography>
                      </Box>
                    )}

                    {bugReportData.console_errors.length > 0 && (
                      <Box>
                        <Typography variant="caption" color="text.secondary">
                          Console errors
                        </Typography>
                        <Typography variant="body2">{bugReportData.console_errors.length} captured</Typography>
                      </Box>
                    )}

                    {bugReportData.trace_id && (
                      <Box>
                        <Typography variant="caption" color="text.secondary">
                          Trace ID
                        </Typography>
                        <Typography variant="body2" sx={{ fontFamily: 'monospace' }}>
                          {bugReportData.trace_id}
                        </Typography>
                      </Box>
                    )}
                  </Stack>
                </AccordionDetails>
              </GameAccordion>

              {/* Submit button */}
              <Box sx={{ mt: 'auto', pt: 2 }}>
                <Button
                  variant="contained"
                  fullWidth
                  size="large"
                  onClick={handleSubmit}
                  disabled={status === 'submitting' || !form.what_happened.trim()}
                  startIcon={status === 'submitting' ? <CircularProgress size={16} /> : undefined}
                >
                  {status === 'submitting' ? 'Submitting...' : 'Submit Bug Report'}
                </Button>
              </Box>
            </Box>
          )}
        </Box>
      </Drawer>
    </>
  )
}
