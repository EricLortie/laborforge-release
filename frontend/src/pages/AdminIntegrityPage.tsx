import React from 'react'
import {
  Box,
  Button,
  Collapse,
  Divider,
  FormControl,
  InputLabel,
  MenuItem,
  Paper,
  Select,
  Stack,
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableRow,
  Typography
} from '@mui/material'
import { useQuery } from '@tanstack/react-query'
import {
  buildDevDiagnosticDownloadUrl,
  cleanupExpiredExports,
  deleteSavedExport,
  downloadIntegrityReport,
  downloadSavedExport,
  exportAgentDiagnostics,
  exportConfigAudit,
  exportMCPCatalog,
  getDevDiagnosticTask,
  getExportStorageStats,
  getIntegrityReport,
  getLatestIntegrityReport,
  listDevDiagnosticTasks,
  listIntegrityReports,
  listSavedExports,
  requestIntegrityFollowup,
  runDevDiagnostic,
  runIntegrityReport,
  saveExportToServer,
  type DevDiagnosticKind,
  type DevDiagnosticTask,
  type DiagnosticExport,
  type DiagnosticExportType,
  type IntegrityMode,
  type IntegrityReportFormat,
  type IntegrityScope,
  type IntegrityStatus
} from '../api'
import { useEcosystem } from '../components/EcosystemProvider'
import { useSession } from '../components/SessionManager'
import { useToast } from '../components/ToastContext'
import { GameChip } from '../components/game'

function statusColor(status: IntegrityStatus): 'success' | 'warning' | 'error' | 'default' {
  if (status === 'pass') return 'success'
  if (status === 'warn') return 'warning'
  if (status === 'fail') return 'error'
  return 'default'
}

export default function AdminIntegrityPage() {
  const { user } = useSession()
  const ecosystem = useEcosystem()
  const toast = useToast()
  const isDev = Boolean((import.meta as any)?.env?.DEV)

  const [scope, setScope] = React.useState<IntegrityScope>('platform')
  const [mode, setMode] = React.useState<IntegrityMode>('light')
  const [selectedReportId, setSelectedReportId] = React.useState<number | null>(null)
  const [expandedCheckKey, setExpandedCheckKey] = React.useState<string | null>(null)
  const [statusFilter, setStatusFilter] = React.useState<'all' | IntegrityStatus>('all')

  // Dev diagnostics state
  const [devTaskId, setDevTaskId] = React.useState<string | null>(null)
  const [devKind, setDevKind] = React.useState<DevDiagnosticKind>('migration_integrity')

  // Saved exports state
  const [saveExportType, setSaveExportType] = React.useState<DiagnosticExportType>('logs')
  const [saveExportFormat, setSaveExportFormat] = React.useState<'markdown' | 'json'>('markdown')
  const [isSavingExport, setIsSavingExport] = React.useState(false)
  const [isRunningAll, setIsRunningAll] = React.useState(false)

  const ecosystemId = ecosystem?.id

  const latestQuery = useQuery({
    queryKey: ['integrity', 'latest', scope, ecosystemId],
    queryFn: async () => {
      return await getLatestIntegrityReport({
        scope,
        ecosystemId: scope === 'ecosystem' ? ecosystemId : undefined
      })
    }
  })

  const historyQuery = useQuery({
    queryKey: ['integrity', 'history', scope, ecosystemId],
    queryFn: async () => {
      return await listIntegrityReports({
        scope,
        ecosystemId: scope === 'ecosystem' ? ecosystemId : undefined,
        limit: 50
      })
    }
  })

  const selectedReportQuery = useQuery({
    queryKey: ['integrity', 'report', selectedReportId],
    queryFn: async () => {
      if (!selectedReportId) return null
      return await getIntegrityReport(selectedReportId)
    },
    enabled: Boolean(selectedReportId)
  })

  const canRun = Boolean(user)
  const canRunDevDiagnostics = Boolean(isDev && user?.is_superuser && ecosystemId === 1)

  const devHistoryQuery = useQuery({
    queryKey: ['integrity', 'dev_diagnostics', 'history', ecosystemId],
    queryFn: async () => {
      return await listDevDiagnosticTasks({ limit: 25 })
    },
    enabled: Boolean(canRunDevDiagnostics),
    refetchInterval: 5000
  })

  const devTaskQuery = useQuery({
    queryKey: ['integrity', 'dev_diagnostics', devTaskId],
    queryFn: async () => {
      if (!devTaskId) return null
      return await getDevDiagnosticTask(devTaskId)
    },
    enabled: Boolean(devTaskId && canRunDevDiagnostics),
    refetchInterval: (data: any) => {
      const status = String(data?.status || '').toLowerCase()
      if (!status) return false
      if (['completed', 'failed', 'cancelled'].includes(status)) return false
      return 2000
    }
  })

  // Saved exports queries
  const savedExportsQuery = useQuery({
    queryKey: ['integrity', 'saved_exports'],
    queryFn: async () => {
      return await listSavedExports({ limit: 20 })
    },
    enabled: Boolean(user?.is_superuser)
  })

  const exportStatsQuery = useQuery({
    queryKey: ['integrity', 'export_stats'],
    queryFn: async () => {
      return await getExportStorageStats()
    },
    enabled: Boolean(user?.is_superuser)
  })

  const handleRunDevDiagnostic = async () => {
    if (!canRunDevDiagnostics) return
    try {
      const res = await runDevDiagnostic(devKind)
      setDevTaskId(res.task_id)
      toast.showToast(`Dev diagnostic queued (${devKind})`, 'success')
      await devHistoryQuery.refetch()
      await devTaskQuery.refetch()
    } catch (e: any) {
      toast.showToast(e?.response?.data?.detail || 'Failed to start dev diagnostic', 'error')
    }
  }

  const handleRunNow = async () => {
    if (!canRun) return
    try {
      const res = await runIntegrityReport({
        scope,
        mode,
        ecosystemId: scope === 'ecosystem' ? ecosystemId : undefined
      })
      toast.showToast(`Integrity report created (id=${res.report_id}, status=${res.status})`, 'success')
      await latestQuery.refetch()
      await historyQuery.refetch()
    } catch (e: any) {
      toast.showToast(e?.response?.data?.detail || 'Failed to run integrity report', 'error')
    }
  }

  const latest = latestQuery.data
  const activeReport = (selectedReportQuery.data as any) || (latest as any)
  const checks = (activeReport as any)?.checks as any[] | undefined
  const activeReportId = (activeReport as any)?.id as number | undefined

  const filteredChecks = React.useMemo(() => {
    if (!checks) return []
    if (statusFilter === 'all') return checks
    return checks.filter((c: any) => c?.status === statusFilter)
  }, [checks, statusFilter])

  const handleCreateFollowup = async () => {
    if (!activeReportId) return
    try {
      const res = await requestIntegrityFollowup(activeReportId)
      if (res.status === 'created') {
        toast.showToast(`Admin Agent follow-up task created (${res.task_id})`, 'success')
      } else {
        toast.showToast(`Follow-up already exists (${res.task_id || res.reason || 'skipped'})`, 'info')
      }
    } catch (e: any) {
      toast.showToast(e?.response?.data?.detail || 'Failed to create follow-up task', 'error')
    }
  }

  const handleDownloadReport = async (format: IntegrityReportFormat) => {
    if (!activeReportId) return
    try {
      await downloadIntegrityReport(activeReportId, format)
      toast.showToast(`Report downloaded (${format})`, 'success')
    } catch (e: any) {
      toast.showToast(e?.response?.data?.detail || 'Failed to download report', 'error')
    }
  }

  const handleSaveExportToServer = async () => {
    if (isSavingExport) return
    setIsSavingExport(true)
    try {
      const result = await saveExportToServer(saveExportType, saveExportFormat, {
        ecosystemId: scope === 'ecosystem' ? ecosystemId : undefined
      })
      toast.showToast(`Export saved to server: ${result.export.filename}`, 'success')
      await savedExportsQuery.refetch()
      await exportStatsQuery.refetch()
    } catch (e: any) {
      toast.showToast(e?.response?.data?.detail || 'Failed to save export', 'error')
    } finally {
      setIsSavingExport(false)
    }
  }

  const handleDeleteSavedExport = async (exportId: number) => {
    try {
      await deleteSavedExport(exportId)
      toast.showToast('Export deleted', 'success')
      await savedExportsQuery.refetch()
      await exportStatsQuery.refetch()
    } catch (e: any) {
      toast.showToast(e?.response?.data?.detail || 'Failed to delete export', 'error')
    }
  }

  const handleDownloadSavedExport = async (exportId: number) => {
    try {
      await downloadSavedExport(exportId)
      toast.showToast('Export downloaded', 'success')
    } catch (e: any) {
      toast.showToast(e?.response?.data?.detail || 'Failed to download export', 'error')
    }
  }

  const handleCleanupExports = async () => {
    try {
      const result = await cleanupExpiredExports()
      toast.showToast(`Cleaned up ${result.deleted_expired} expired exports, ${result.deleted_orphaned_files} orphaned files`, 'success')
      await savedExportsQuery.refetch()
      await exportStatsQuery.refetch()
    } catch (e: any) {
      toast.showToast(e?.response?.data?.detail || 'Failed to cleanup exports', 'error')
    }
  }

  const handleRunAllAndSave = async () => {
    if (isRunningAll) return
    setIsRunningAll(true)

    const exportTypes: DiagnosticExportType[] = ['logs', 'config_audit', 'mcp_catalog', 'agent_diagnostics', 'integrity']
    let successCount = 0
    let failCount = 0

    try {
      // 1. Run integrity report first
      toast.showToast('Running integrity checks...', 'info')
      try {
        await runIntegrityReport({
          scope,
          mode,
          ecosystemId: scope === 'ecosystem' ? ecosystemId : undefined
        })
        successCount++
      } catch (e: any) {
        failCount++
        console.error('Integrity report failed:', e)
      }

      // 2. Save all export types to server
      for (const exportType of exportTypes) {
        try {
          await saveExportToServer(exportType, 'markdown', {
            ecosystemId: scope === 'ecosystem' ? ecosystemId : undefined
          })
          successCount++
        } catch (e: any) {
          failCount++
          console.error(`Export ${exportType} failed:`, e)
        }
      }

      // 3. Refresh queries
      await Promise.all([
        latestQuery.refetch(),
        historyQuery.refetch(),
        savedExportsQuery.refetch(),
        exportStatsQuery.refetch(),
      ])

      if (failCount === 0) {
        toast.showToast(`All ${successCount} operations completed successfully`, 'success')
      } else {
        toast.showToast(`Completed: ${successCount} succeeded, ${failCount} failed`, 'warning')
      }
    } catch (e: any) {
      toast.showToast('Run all failed: ' + (e?.message || 'Unknown error'), 'error')
    } finally {
      setIsRunningAll(false)
    }
  }

  return (
    <Box sx={{ p: 3 }}>
      <Stack direction={{ xs: 'column', md: 'row' }} spacing={2} alignItems={{ md: 'center' }} justifyContent="space-between">
        <Box>
          <Typography variant="h5" fontWeight={700}>
            System Integrity
          </Typography>
          <Typography variant="body2" color="text.secondary">
            Readiness checks for seeded systems, MCP surfaces, jobs, tasks, and social features.
          </Typography>
        </Box>

        <Stack direction={{ xs: 'column', sm: 'row' }} spacing={1} alignItems={{ sm: 'center' }}>
          <FormControl size="small" sx={{ minWidth: 160 }}>
            <InputLabel>Scope</InputLabel>
            <Select
              label="Scope"
              value={scope}
              onChange={(e) => setScope(e.target.value as IntegrityScope)}
            >
              <MenuItem value="platform">Platform</MenuItem>
              <MenuItem value="ecosystem">Ecosystem</MenuItem>
            </Select>
          </FormControl>

          <FormControl size="small" sx={{ minWidth: 160 }}>
            <InputLabel>Mode</InputLabel>
            <Select
              label="Mode"
              value={mode}
              onChange={(e) => setMode(e.target.value as IntegrityMode)}
            >
              <MenuItem value="light">Light (scheduled)</MenuItem>
              <MenuItem value="deep">Deep (manual)</MenuItem>
            </Select>
          </FormControl>

          <Button variant="contained" onClick={handleRunNow} disabled={!canRun || latestQuery.isFetching}>
            Run now
          </Button>
          {user?.is_superuser && (
            <Button
              variant="outlined"
              onClick={handleRunAllAndSave}
              disabled={isRunningAll || !canRun}
              title="Run integrity checks and save all diagnostic exports to server"
            >
              {isRunningAll ? 'Running...' : 'Run All & Save'}
            </Button>
          )}
        </Stack>
      </Stack>

      <Box sx={{ mt: 3 }}>
        <Paper sx={{ p: 2 }}>
          <Stack direction={{ xs: 'column', sm: 'row' }} spacing={2} alignItems={{ sm: 'center' }} justifyContent="space-between">
            <Stack spacing={0.5}>
              <Typography variant="subtitle2" color="text.secondary">
                {selectedReportId ? 'Selected report' : 'Latest report'}
              </Typography>
              {latest ? (
                <Stack direction="row" spacing={1} alignItems="center">
                  <GameChip
                    size="small"
                    label={((activeReport?.status || 'unknown') as string).toUpperCase()}
                    color={statusColor((activeReport?.status || 'pass') as IntegrityStatus)}
                    variant="filled"
                  />
                  <Typography variant="body2" color="text.secondary">
                    {activeReport?.created_at ? `Run at ${new Date(activeReport.created_at).toLocaleString()}` : 'Run time unavailable'}
                  </Typography>
                </Stack>
              ) : (
                <Typography variant="body2" color="text.secondary">
                  {latestQuery.isLoading ? 'Loading...' : 'No report found yet.'}
                </Typography>
              )}
            </Stack>

            {activeReport?.summary?.counts ? (
              <Stack direction={{ xs: 'column', sm: 'row' }} spacing={1} alignItems={{ sm: 'center' }}>
                <Stack direction="row" spacing={1} alignItems="center">
                  <GameChip size="small" label={`Fail: ${activeReport.summary.counts.fail ?? 0}`} color="error" variant="outlined" />
                  <GameChip size="small" label={`Warn: ${activeReport.summary.counts.warn ?? 0}`} color="warning" variant="outlined" />
                  <GameChip size="small" label={`Pass: ${activeReport.summary.counts.pass ?? 0}`} color="success" variant="outlined" />
                </Stack>
                <Stack direction="row" spacing={1}>
                  <Button size="small" variant="outlined" onClick={() => handleDownloadReport('markdown')} disabled={!activeReportId}>
                    Download MD
                  </Button>
                  <Button size="small" variant="outlined" onClick={() => handleDownloadReport('json')} disabled={!activeReportId}>
                    Download JSON
                  </Button>
                  <Button size="small" variant="outlined" onClick={handleCreateFollowup} disabled={!activeReportId}>
                    Create Admin Agent follow-up
                  </Button>
                </Stack>
              </Stack>
            ) : null}
          </Stack>
        </Paper>
      </Box>

      {/* Quick Exports - consolidated table (superadmin only) */}
      {user?.is_superuser && (
        <Box sx={{ mt: 3 }}>
          <Paper sx={{ p: 2 }}>
            <Typography variant="subtitle1" fontWeight={700} sx={{ mb: 1 }}>
              Quick Exports
            </Typography>
            <Table size="small">
              <TableHead>
                <TableRow>
                  <TableCell>Export</TableCell>
                  <TableCell>Description</TableCell>
                  <TableCell sx={{ width: 140 }}>Actions</TableCell>
                </TableRow>
              </TableHead>
              <TableBody>
                <TableRow>
                  <TableCell sx={{ fontWeight: 600 }}>Config Audit</TableCell>
                  <TableCell sx={{ color: 'text.secondary', fontSize: 13 }}>
                    Ecosystems, MCP servers, providers, security settings
                  </TableCell>
                  <TableCell>
                    <Stack direction="row" spacing={0.5}>
                      <Button
                        size="small"
                        variant="outlined"
                        onClick={async () => {
                          try {
                            await exportConfigAudit('markdown')
                            toast.showToast('Config audit downloaded', 'success')
                          } catch (e: any) {
                            toast.showToast(e?.response?.data?.detail || 'Failed', 'error')
                          }
                        }}
                      >
                        MD
                      </Button>
                      <Button
                        size="small"
                        variant="outlined"
                        onClick={async () => {
                          try {
                            await exportConfigAudit('json')
                            toast.showToast('Config audit downloaded', 'success')
                          } catch (e: any) {
                            toast.showToast(e?.response?.data?.detail || 'Failed', 'error')
                          }
                        }}
                      >
                        JSON
                      </Button>
                    </Stack>
                  </TableCell>
                </TableRow>
                <TableRow>
                  <TableCell sx={{ fontWeight: 600 }}>MCP Catalog</TableCell>
                  <TableCell sx={{ color: 'text.secondary', fontSize: 13 }}>
                    MCP servers, instances, tools with schemas
                  </TableCell>
                  <TableCell>
                    <Stack direction="row" spacing={0.5}>
                      <Button
                        size="small"
                        variant="outlined"
                        onClick={async () => {
                          try {
                            await exportMCPCatalog('markdown')
                            toast.showToast('MCP catalog downloaded', 'success')
                          } catch (e: any) {
                            toast.showToast(e?.response?.data?.detail || 'Failed', 'error')
                          }
                        }}
                      >
                        MD
                      </Button>
                      <Button
                        size="small"
                        variant="outlined"
                        onClick={async () => {
                          try {
                            await exportMCPCatalog('json')
                            toast.showToast('MCP catalog downloaded', 'success')
                          } catch (e: any) {
                            toast.showToast(e?.response?.data?.detail || 'Failed', 'error')
                          }
                        }}
                      >
                        JSON
                      </Button>
                    </Stack>
                  </TableCell>
                </TableRow>
                <TableRow>
                  <TableCell sx={{ fontWeight: 600 }}>Agent Diagnostics</TableCell>
                  <TableCell sx={{ color: 'text.secondary', fontSize: 13 }}>
                    Activity, errors, MCP permissions, configuration
                  </TableCell>
                  <TableCell>
                    <Stack direction="row" spacing={0.5}>
                      <Button
                        size="small"
                        variant="outlined"
                        onClick={async () => {
                          try {
                            await exportAgentDiagnostics('markdown')
                            toast.showToast('Agent diagnostics downloaded', 'success')
                          } catch (e: any) {
                            toast.showToast(e?.response?.data?.detail || 'Failed', 'error')
                          }
                        }}
                      >
                        MD
                      </Button>
                      <Button
                        size="small"
                        variant="outlined"
                        onClick={async () => {
                          try {
                            await exportAgentDiagnostics('json')
                            toast.showToast('Agent diagnostics downloaded', 'success')
                          } catch (e: any) {
                            toast.showToast(e?.response?.data?.detail || 'Failed', 'error')
                          }
                        }}
                      >
                        JSON
                      </Button>
                    </Stack>
                  </TableCell>
                </TableRow>
              </TableBody>
            </Table>
          </Paper>
        </Box>
      )}

      {/* Server-side Saved Exports (superadmin only) */}
      {user?.is_superuser && (
        <Box sx={{ mt: 3 }}>
          <Paper sx={{ p: 2 }}>
            <Stack direction="row" spacing={2} alignItems="center" justifyContent="space-between" flexWrap="wrap" useFlexGap>
              <Stack direction="row" spacing={2} alignItems="center" flexWrap="wrap" useFlexGap>
                <Typography variant="subtitle1" fontWeight={700}>
                  Server-Side Exports
                </Typography>
                {exportStatsQuery.data && (
                  <>
                    <GameChip size="small" label={`${exportStatsQuery.data.total_count} files`} variant="outlined" />
                    <GameChip size="small" label={`${(exportStatsQuery.data.total_size_bytes / 1024).toFixed(1)} KB`} variant="outlined" />
                    {exportStatsQuery.data.expired_count > 0 && (
                      <GameChip size="small" label={`${exportStatsQuery.data.expired_count} expired`} color="warning" variant="outlined" />
                    )}
                  </>
                )}
              </Stack>
              <Stack direction="row" spacing={1} alignItems="center" flexWrap="wrap" useFlexGap>
                <FormControl size="small" sx={{ minWidth: 140 }}>
                  <InputLabel>Type</InputLabel>
                  <Select
                    label="Type"
                    value={saveExportType}
                    onChange={(e) => setSaveExportType(e.target.value as DiagnosticExportType)}
                  >
                    <MenuItem value="logs">Logs</MenuItem>
                    <MenuItem value="config_audit">Config Audit</MenuItem>
                    <MenuItem value="mcp_catalog">MCP Catalog</MenuItem>
                    <MenuItem value="agent_diagnostics">Agent Diagnostics</MenuItem>
                    <MenuItem value="integrity">Integrity Report</MenuItem>
                  </Select>
                </FormControl>
                <FormControl size="small" sx={{ minWidth: 100 }}>
                  <InputLabel>Format</InputLabel>
                  <Select
                    label="Format"
                    value={saveExportFormat}
                    onChange={(e) => setSaveExportFormat(e.target.value as 'markdown' | 'json')}
                  >
                    <MenuItem value="markdown">MD</MenuItem>
                    <MenuItem value="json">JSON</MenuItem>
                  </Select>
                </FormControl>
                <Button
                  size="small"
                  variant="contained"
                  onClick={handleSaveExportToServer}
                  disabled={isSavingExport}
                >
                  {isSavingExport ? 'Saving...' : 'Save'}
                </Button>
                <Button size="small" variant="outlined" onClick={handleCleanupExports}>
                  Cleanup
                </Button>
              </Stack>
            </Stack>

            {/* Saved exports list */}
            <Box sx={{ mt: 1.5 }}>

              {savedExportsQuery.isLoading ? (
                <Typography variant="body2" color="text.secondary">Loading...</Typography>
              ) : savedExportsQuery.isError ? (
                <Typography variant="body2" color="text.secondary">Unable to load.</Typography>
              ) : !savedExportsQuery.data?.exports || savedExportsQuery.data.exports.length === 0 ? (
                <Typography variant="body2" color="text.secondary">No exports saved yet.</Typography>
              ) : (
                <Table size="small">
                  <TableHead>
                    <TableRow>
                      <TableCell>Type</TableCell>
                      <TableCell>File</TableCell>
                      <TableCell>Size</TableCell>
                      <TableCell>Created</TableCell>
                      <TableCell sx={{ width: 100 }}>Actions</TableCell>
                    </TableRow>
                  </TableHead>
                  <TableBody>
                    {savedExportsQuery.data.exports.map((exp: DiagnosticExport) => (
                      <TableRow key={exp.id}>
                        <TableCell>
                          <GameChip size="small" label={`${exp.export_type}.${exp.format === 'markdown' ? 'md' : 'json'}`} variant="outlined" sx={{ fontFamily: 'monospace', fontSize: 11 }} />
                        </TableCell>
                        <TableCell sx={{ fontFamily: 'monospace', fontSize: 11 }}>{exp.filename}</TableCell>
                        <TableCell sx={{ fontSize: 12 }}>{exp.file_size_bytes ? `${(exp.file_size_bytes / 1024).toFixed(1)}K` : '-'}</TableCell>
                        <TableCell sx={{ fontSize: 12 }}>{exp.created_at ? new Date(exp.created_at).toLocaleString() : '-'}</TableCell>
                        <TableCell>
                          <Stack direction="row" spacing={0.5}>
                            <Button size="small" variant="text" onClick={() => handleDownloadSavedExport(exp.id)}>DL</Button>
                            <Button size="small" variant="text" color="error" onClick={() => handleDeleteSavedExport(exp.id)}>X</Button>
                          </Stack>
                        </TableCell>
                      </TableRow>
                    ))}
                  </TableBody>
                </Table>
              )}
            </Box>
          </Paper>
        </Box>
      )}

      {/* Dev-only developer diagnostics (superadmin only, ecosystem 1) */}
      {canRunDevDiagnostics && (
        <Box sx={{ mt: 3 }}>
          <Paper sx={{ p: 2 }}>
            <Stack direction={{ xs: 'column', md: 'row' }} spacing={2} alignItems={{ md: 'center' }} justifyContent="space-between">
              <Box>
                <Typography variant="subtitle1" fontWeight={700}>
                  Developer Diagnostics (Dev only)
                </Typography>
                <Typography variant="body2" color="text.secondary">
                  Background checks that validate migrations and code parsing. Intended for development environments only.
                </Typography>
              </Box>
              <Stack direction={{ xs: 'column', sm: 'row' }} spacing={1} alignItems={{ sm: 'center' }}>
                <FormControl size="small" sx={{ minWidth: 220 }}>
                  <InputLabel>Diagnostic</InputLabel>
                  <Select
                    label="Diagnostic"
                    value={devKind}
                    onChange={(e) => setDevKind(e.target.value as DevDiagnosticKind)}
                  >
                    <MenuItem value="migration_integrity">Migration integrity (fresh upgrade)</MenuItem>
                    <MenuItem value="python_syntax_integrity">Python syntax integrity (compileall)</MenuItem>
                    <MenuItem value="python_symbol_index">Export python symbol index (no code)</MenuItem>
                  </Select>
                </FormControl>
                <Button
                  variant="outlined"
                  onClick={handleRunDevDiagnostic}
                  disabled={devTaskQuery.isFetching}
                >
                  Run diagnostic
                </Button>
              </Stack>
            </Stack>

            {devTaskId && (
              <Box sx={{ mt: 2 }}>
                <Divider sx={{ mb: 2 }} />
                <Stack spacing={1}>
                  <Typography variant="body2" color="text.secondary">
                    Latest dev diagnostic task: <b>{devTaskId}</b>
                  </Typography>
                  {devTaskQuery.data ? (
                    <>
                      <Stack direction="row" spacing={1} alignItems="center">
                        <GameChip
                          size="small"
                          label={String((devTaskQuery.data as any).status || '').toUpperCase()}
                          color={
                            String((devTaskQuery.data as any).status || '').toLowerCase() === 'completed'
                              ? 'success'
                              : String((devTaskQuery.data as any).status || '').toLowerCase() === 'failed'
                              ? 'error'
                              : 'info'
                          }
                          variant="filled"
                        />
                        <Typography variant="body2" color="text.secondary">
                          {String((devTaskQuery.data as any).result || '')}
                        </Typography>
                      </Stack>
                      {(devTaskQuery.data as any).error ? (
                        <Typography variant="body2" color="error">
                          {(devTaskQuery.data as any).error}
                        </Typography>
                      ) : null}

                      {Array.isArray((devTaskQuery.data as any).tool_results?.artifact_files) &&
                      (devTaskQuery.data as any).tool_results.artifact_files.length > 0 ? (
                        <Stack direction="row" spacing={1} flexWrap="wrap" useFlexGap>
                          {(devTaskQuery.data as any).tool_results.artifact_files.map((f: any, idx: number) => {
                            const name = String(f?.name || '')
                            if (!name) return null
                            const href = buildDevDiagnosticDownloadUrl(devTaskId, name)
                            return (
                              <Button
                                key={`${name}-${idx}`}
                                size="small"
                                variant="outlined"
                                component="a"
                                href={href}
                                target="_blank"
                                rel="noreferrer"
                              >
                                Download {name}
                              </Button>
                            )
                          })}
                        </Stack>
                      ) : null}
                    </>
                  ) : (
                    <Typography variant="body2" color="text.secondary">
                      {devTaskQuery.isFetching ? 'Loading task status...' : 'No task data available.'}
                    </Typography>
                  )}
                </Stack>
              </Box>
            )}

            <Box sx={{ mt: 2 }}>
              <Divider sx={{ mb: 2 }} />
              <Typography variant="subtitle2" color="text.secondary" sx={{ mb: 1 }}>
                Recent diagnostics
              </Typography>

              {devHistoryQuery.isLoading ? (
                <Typography variant="body2" color="text.secondary">
                  Loading history...
                </Typography>
              ) : devHistoryQuery.isError ? (
                <Typography variant="body2" color="text.secondary">
                  Unable to load dev diagnostics history.
                </Typography>
              ) : !devHistoryQuery.data || devHistoryQuery.data.length === 0 ? (
                <Typography variant="body2" color="text.secondary">
                  No dev diagnostics have been run yet.
                </Typography>
              ) : (
                <Table size="small">
                  <TableHead>
                    <TableRow>
                      <TableCell>Task</TableCell>
                      <TableCell>Status</TableCell>
                      <TableCell>Created</TableCell>
                      <TableCell>Result</TableCell>
                    </TableRow>
                  </TableHead>
                  <TableBody>
                    {devHistoryQuery.data.map((t: DevDiagnosticTask) => {
                      const status = String(t.status || '').toLowerCase()
                      const color =
                        status === 'completed' ? 'success' : status === 'failed' ? 'error' : 'default'
                      return (
                        <TableRow
                          key={t.task_id}
                          hover
                          sx={{ cursor: 'pointer' }}
                          onClick={() => setDevTaskId(t.task_id)}
                        >
                          <TableCell>
                            <Typography variant="body2" sx={{ fontFamily: 'monospace' }}>
                              {t.task_id}
                            </Typography>
                          </TableCell>
                          <TableCell>
                            <GameChip size="small" label={String(t.status || '').toUpperCase()} color={color as any} variant="outlined" />
                          </TableCell>
                          <TableCell>
                            <Typography variant="body2" color="text.secondary">
                              {t.created_at ? new Date(t.created_at).toLocaleString() : '—'}
                            </Typography>
                          </TableCell>
                          <TableCell>
                            <Typography variant="body2" color="text.secondary">
                              {t.result || t.error || '—'}
                            </Typography>
                          </TableCell>
                        </TableRow>
                      )
                    })}
                  </TableBody>
                </Table>
              )}
            </Box>
          </Paper>
        </Box>
      )}

      <Box sx={{ mt: 3 }}>
        <Paper sx={{ p: 2 }}>
          <Typography variant="subtitle1" fontWeight={700}>
            Checks
          </Typography>
          <Divider sx={{ my: 2 }} />

          <Stack direction="row" spacing={1} sx={{ mb: 2, flexWrap: 'wrap' }}>
            <GameChip
              size="small"
              label="All"
              variant={statusFilter === 'all' ? 'filled' : 'outlined'}
              onClick={() => setStatusFilter('all')}
            />
            <GameChip
              size="small"
              color="error"
              label="Fail"
              variant={statusFilter === 'fail' ? 'filled' : 'outlined'}
              onClick={() => setStatusFilter('fail')}
            />
            <GameChip
              size="small"
              color="warning"
              label="Warn"
              variant={statusFilter === 'warn' ? 'filled' : 'outlined'}
              onClick={() => setStatusFilter('warn')}
            />
            <GameChip
              size="small"
              color="success"
              label="Pass"
              variant={statusFilter === 'pass' ? 'filled' : 'outlined'}
              onClick={() => setStatusFilter('pass')}
            />
          </Stack>

          {latestQuery.isError ? (
            <Typography variant="body2" color="text.secondary">
              Unable to load integrity report. Platform scope requires a superuser.
            </Typography>
          ) : !filteredChecks || filteredChecks.length === 0 ? (
            <Typography variant="body2" color="text.secondary">
              No check details available.
            </Typography>
          ) : (
            <Table size="small">
              <TableHead>
                <TableRow>
                  <TableCell>Status</TableCell>
                  <TableCell>Check</TableCell>
                  <TableCell>Message</TableCell>
                </TableRow>
              </TableHead>
              <TableBody>
                {filteredChecks.map((c: any) => (
                  <React.Fragment key={c.check_key}>
                    <TableRow
                      hover
                      onClick={() => setExpandedCheckKey(expandedCheckKey === c.check_key ? null : c.check_key)}
                      sx={{ cursor: 'pointer' }}
                    >
                    <TableCell sx={{ width: 110 }}>
                      <GameChip size="small" label={(c.status || 'unknown').toUpperCase()} color={statusColor(c.status)} />
                    </TableCell>
                    <TableCell sx={{ fontFamily: 'monospace' }}>{c.check_key}</TableCell>
                    <TableCell>{c.message}</TableCell>
                    </TableRow>
                    <TableRow>
                      <TableCell colSpan={3} sx={{ p: 0, borderBottom: 0 }}>
                        <Collapse in={expandedCheckKey === c.check_key} timeout="auto" unmountOnExit>
                          <Box sx={{ p: 2, bgcolor: 'background.paper' }}>
                            {Array.isArray(c.recommendations) && c.recommendations.length > 0 ? (
                              <Box sx={{ mb: 2 }}>
                                <Typography variant="subtitle2" fontWeight={700}>
                                  Recommendations
                                </Typography>
                                <Box component="ul" sx={{ m: 0, pl: 2 }}>
                                  {c.recommendations.map((r: string, idx: number) => (
                                    <li key={idx}>
                                      <Typography variant="body2" color="text.secondary">
                                        {r}
                                      </Typography>
                                    </li>
                                  ))}
                                </Box>
                              </Box>
                            ) : null}

                            <Typography variant="subtitle2" fontWeight={700}>
                              Details
                            </Typography>
                            <Box
                              component="pre"
                              sx={{
                                mt: 1,
                                mb: 0,
                                p: 2,
                                borderRadius: 1,
                                bgcolor: 'grey.900',
                                color: 'grey.100',
                                overflow: 'auto',
                                fontSize: 12
                              }}
                            >
                              {JSON.stringify(c.details || {}, null, 2)}
                            </Box>
                          </Box>
                        </Collapse>
                      </TableCell>
                    </TableRow>
                  </React.Fragment>
                ))}
              </TableBody>
            </Table>
          )}
        </Paper>
      </Box>

      <Box sx={{ mt: 3 }}>
        <Paper sx={{ p: 2 }}>
          <Typography variant="subtitle1" fontWeight={700}>
            History
          </Typography>
          <Divider sx={{ my: 2 }} />

          {historyQuery.data && historyQuery.data.length > 0 ? (
            <Table size="small">
              <TableHead>
                <TableRow>
                  <TableCell>ID</TableCell>
                  <TableCell>Status</TableCell>
                  <TableCell>Mode</TableCell>
                  <TableCell>Created</TableCell>
                </TableRow>
              </TableHead>
              <TableBody>
                {historyQuery.data.map((r) => (
                  <TableRow
                    key={r.id}
                    hover
                    onClick={() => setSelectedReportId(r.id)}
                    sx={{ cursor: 'pointer' }}
                  >
                    <TableCell sx={{ fontFamily: 'monospace' }}>{r.id}</TableCell>
                    <TableCell>
                      <GameChip size="small" label={(r.status || 'unknown').toUpperCase()} color={statusColor(r.status)} />
                    </TableCell>
                    <TableCell>{r.mode}</TableCell>
                    <TableCell>{r.created_at ? new Date(r.created_at).toLocaleString() : '-'}</TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          ) : (
            <Typography variant="body2" color="text.secondary">
              {historyQuery.isLoading ? 'Loading...' : 'No historical reports found.'}
            </Typography>
          )}
        </Paper>
      </Box>
    </Box>
  )
}

