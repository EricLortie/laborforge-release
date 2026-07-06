import React, { useMemo, useState } from 'react'
import BugReportIcon from '@mui/icons-material/BugReport'
import BuildIcon from '@mui/icons-material/Build'
import ChatIcon from '@mui/icons-material/Chat'
import CheckCircleOutlineIcon from '@mui/icons-material/CheckCircleOutline'
import DownloadIcon from '@mui/icons-material/Download'
import ErrorOutlineIcon from '@mui/icons-material/ErrorOutline'
import ExpandLessIcon from '@mui/icons-material/ExpandLess'
import ExpandMoreIcon from '@mui/icons-material/ExpandMore'
import HealthAndSafetyIcon from '@mui/icons-material/HealthAndSafety'
import InfoOutlinedIcon from '@mui/icons-material/InfoOutlined'
import LoopIcon from '@mui/icons-material/Loop'
import RefreshIcon from '@mui/icons-material/Refresh'
import SmartToyIcon from '@mui/icons-material/SmartToy'
import TimerIcon from '@mui/icons-material/Timer'
import WarningAmberIcon from '@mui/icons-material/WarningAmber'
import {
  Alert,
  Box,
  Collapse,
  Divider,
  FormControl,
  Grid,
  IconButton,
  InputLabel,
  LinearProgress,
  MenuItem,
  Select,
  Skeleton,
  Table,
  TableBody,
  TableCell,
  TableContainer,
  TableHead,
  TableRow,
  TextField,
  Typography
} from '@mui/material'
import { BarChart, DoughnutChart } from '../../components/AnalyticsCharts'
import { GameCard, GameChip, GameTooltip } from '../../components/game'
import {
  CATEGORY_CONFIG,
  SEVERITY_CONFIG,
  calculateHealthScore,
  getSeverityColor,
  type ConversationDiagnostic,
  type DiagnosticReport,
  type IssueSeverity
} from '../../types/conversationDiagnostics'
import { useDiagnostics, useDiagnosticsExport } from './hooks/useDiagnostics'
/**
 * DiagnosticsView (Conversation Health)
 *
 * Dashboard for analyzing conversation quality and detecting issues.
 * Displays tool loops, validation errors, severity breakdown, and affected agents.
 */

// =============================================================================
// SUBCOMPONENTS
// =============================================================================

interface HealthScoreGaugeProps {
  score: number
  size?: number
}

const HealthScoreGauge: React.FC<HealthScoreGaugeProps> = ({ score, size = 120 }) => {
  const getColor = (s: number) => {
    if (s >= 80) return '#4caf50'
    if (s >= 60) return '#ff9800'
    return '#f44336'
  }

  const color = getColor(score)
  const circumference = 2 * Math.PI * 45
  const strokeDashoffset = circumference - (score / 100) * circumference

  return (
    <Box sx={{ position: 'relative', width: size, height: size }}>
      <svg width={size} height={size} viewBox="0 0 100 100">
        {/* Background circle */}
        <circle
          cx="50"
          cy="50"
          r="45"
          fill="none"
          stroke="rgba(255,255,255,0.1)"
          strokeWidth="8"
        />
        {/* Progress circle */}
        <circle
          cx="50"
          cy="50"
          r="45"
          fill="none"
          stroke={color}
          strokeWidth="8"
          strokeLinecap="round"
          strokeDasharray={circumference}
          strokeDashoffset={strokeDashoffset}
          transform="rotate(-90 50 50)"
          style={{ transition: 'stroke-dashoffset 0.5s ease-in-out' }}
        />
      </svg>
      <Box
        sx={{
          position: 'absolute',
          top: '50%',
          left: '50%',
          transform: 'translate(-50%, -50%)',
          textAlign: 'center',
        }}
      >
        <Typography variant="h4" sx={{ fontWeight: 700, color, lineHeight: 1 }}>
          {Math.round(score)}
        </Typography>
        <Typography variant="caption" sx={{ color: 'text.secondary' }}>
          Health
        </Typography>
      </Box>
    </Box>
  )
}

interface SeverityCardProps {
  severity: IssueSeverity | 'healthy'
  count: number
  total: number
  icon: React.ReactNode
}

const SeverityCard: React.FC<SeverityCardProps> = ({ severity, count, total, icon }) => {
  const config = severity === 'healthy'
    ? { label: 'Healthy', color: '#4caf50', bgColor: 'rgba(76, 175, 80, 0.1)' }
    : SEVERITY_CONFIG[severity]

  const percentage = total > 0 ? (count / total) * 100 : 0

  return (
    <Box
      sx={{
        p: 2,
        borderRadius: 2,
        bgcolor: config.bgColor,
        border: `1px solid ${config.color}33`,
        display: 'flex',
        flexDirection: 'column',
        alignItems: 'center',
        minWidth: 100,
      }}
    >
      <Box sx={{ color: config.color, mb: 1 }}>{icon}</Box>
      <Typography variant="h5" sx={{ fontWeight: 700, color: config.color }}>
        {count}
      </Typography>
      <Typography variant="caption" sx={{ color: 'text.secondary' }}>
        {config.label}
      </Typography>
      <LinearProgress
        variant="determinate"
        value={percentage}
        sx={{
          width: '100%',
          mt: 1,
          height: 4,
          borderRadius: 2,
          bgcolor: 'rgba(255,255,255,0.1)',
          '& .MuiLinearProgress-bar': { bgcolor: config.color },
        }}
      />
    </Box>
  )
}

interface IssueRowProps {
  conversation: ConversationDiagnostic
  onNavigate?: (id: number) => void
}

const IssueRow: React.FC<IssueRowProps> = ({ conversation, onNavigate }) => {
  const [expanded, setExpanded] = useState(false)
  const severityConfig = SEVERITY_CONFIG[conversation.max_severity]

  return (
    <>
      <TableRow
        hover
        onClick={() => setExpanded(!expanded)}
        sx={{ cursor: 'pointer', '& > *': { borderBottom: 'unset' } }}
      >
        <TableCell padding="checkbox">
          <IconButton size="small">
            {expanded ? <ExpandLessIcon /> : <ExpandMoreIcon />}
          </IconButton>
        </TableCell>
        <TableCell>
          <GameChip
            label={severityConfig.icon}
            size="small"
            sx={{
              bgcolor: severityConfig.bgColor,
              color: severityConfig.color,
              fontWeight: 600,
              minWidth: 32,
            }}
          />
        </TableCell>
        <TableCell>
          <Typography variant="body2" sx={{ fontWeight: 500 }}>
            {conversation.title.slice(0, 50)}
            {conversation.title.length > 50 ? '...' : ''}
          </Typography>
          <Typography variant="caption" sx={{ color: 'text.secondary' }}>
            ID: {conversation.conversation_id}
          </Typography>
        </TableCell>
        <TableCell>
          <Typography variant="body2">{conversation.agent_name || 'Unknown'}</Typography>
        </TableCell>
        <TableCell align="center">
          <Typography variant="body2">{conversation.issues.length}</Typography>
        </TableCell>
        <TableCell align="center">
          <Typography variant="body2">{conversation.tool_call_count}</Typography>
        </TableCell>
      </TableRow>
      <TableRow>
        <TableCell style={{ paddingBottom: 0, paddingTop: 0 }} colSpan={6}>
          <Collapse in={expanded} timeout="auto" unmountOnExit>
            <Box sx={{ py: 2, px: 1 }}>
              <Typography variant="subtitle2" sx={{ mb: 1 }}>
                Issues Detected:
              </Typography>
              {conversation.issues.map((issue, idx) => (
                <Box
                  key={idx}
                  sx={{
                    display: 'flex',
                    alignItems: 'flex-start',
                    gap: 1,
                    mb: 1,
                    p: 1,
                    borderRadius: 1,
                    bgcolor: SEVERITY_CONFIG[issue.severity].bgColor,
                  }}
                >
                  <Typography sx={{ fontSize: 16 }}>
                    {CATEGORY_CONFIG[issue.category]?.icon || '?'}
                  </Typography>
                  <Box>
                    <Typography variant="body2" sx={{ fontWeight: 500 }}>
                      {CATEGORY_CONFIG[issue.category]?.label || issue.category}
                    </Typography>
                    <Typography variant="caption" sx={{ color: 'text.secondary' }}>
                      {issue.message}
                    </Typography>
                  </Box>
                </Box>
              ))}
              {conversation.unique_tools.length > 0 && (
                <Box sx={{ mt: 2 }}>
                  <Typography variant="subtitle2" sx={{ mb: 0.5 }}>
                    Tools Used:
                  </Typography>
                  <Box sx={{ display: 'flex', flexWrap: 'wrap', gap: 0.5 }}>
                    {conversation.unique_tools.map((tool) => (
                      <GameChip
                        key={tool}
                        label={tool}
                        size="small"
                        variant="outlined"
                        sx={{ fontSize: '0.7rem' }}
                      />
                    ))}
                  </Box>
                </Box>
              )}
            </Box>
          </Collapse>
        </TableCell>
      </TableRow>
    </>
  )
}

// =============================================================================
// MAIN VIEW
// =============================================================================

interface DiagnosticsViewProps {
  ecosystemSlug?: string
}

export const DiagnosticsView: React.FC<DiagnosticsViewProps> = ({ ecosystemSlug }) => {
  const [limit, setLimit] = useState(100)
  const [agentFilter, setAgentFilter] = useState<string>('')
  const [showHealthy, setShowHealthy] = useState(false)

  const {
    data,
    isLoading,
    error,
    refetch,
    isFetching,
  } = useDiagnostics({
    limit,
    include_healthy: showHealthy,
    enabled: true,
  })

  const { downloadMarkdown, downloadJson } = useDiagnosticsExport()

  // Compute derived data
  const healthScore = useMemo(() => {
    if (!data?.summary) return 100
    return calculateHealthScore(data.summary)
  }, [data])

  const categoryChartData = useMemo(() => {
    if (!data?.summary?.issues_by_category) return null
    const entries = Object.entries(data.summary.issues_by_category)
      .sort((a, b) => b[1] - a[1])
      .slice(0, 8)

    if (entries.length === 0) return null

    return {
      labels: entries.map(([cat]) => CATEGORY_CONFIG[cat as keyof typeof CATEGORY_CONFIG]?.label || cat),
      datasets: [
        {
          label: 'Issues',
          data: entries.map(([, count]) => count),
          backgroundColor: [
            '#f44336',
            '#ff9800',
            '#2196f3',
            '#9c27b0',
            '#00bcd4',
            '#4caf50',
            '#ff5722',
            '#607d8b',
          ],
        },
      ],
    }
  }, [data])

  const agentChartData = useMemo(() => {
    if (!data?.summary?.issues_by_agent) return null
    const entries = Object.entries(data.summary.issues_by_agent)
      .map(([agent, issues]) => ({
        agent,
        total: Object.values(issues).reduce((sum, n) => sum + n, 0),
      }))
      .sort((a, b) => b.total - a.total)
      .slice(0, 6)

    if (entries.length === 0) return null

    return {
      labels: entries.map((e) => e.agent),
      datasets: [
        {
          label: 'Issues',
          data: entries.map((e) => e.total),
          backgroundColor: '#ff6b35',
          borderColor: '#ff6b35',
          borderWidth: 1,
        },
      ],
    }
  }, [data])

  const filteredConversations = useMemo(() => {
    if (!data?.conversations) return []
    let convs = data.conversations.filter((c) => c.issues.length > 0)
    if (agentFilter) {
      convs = convs.filter((c) =>
        c.agent_name?.toLowerCase().includes(agentFilter.toLowerCase())
      )
    }
    return convs.slice(0, 50)
  }, [data, agentFilter])

  // Handlers
  const handleExportMarkdown = async () => {
    await downloadMarkdown({ limit, include_healthy: showHealthy })
  }

  const handleExportJson = () => {
    if (data) {
      downloadJson(data)
    }
  }

  // Loading state
  if (isLoading) {
    return (
      <Box sx={{ p: 3 }}>
        <Skeleton variant="rectangular" height={60} sx={{ mb: 2 }} />
        <Grid container spacing={2}>
          {[1, 2, 3, 4].map((i) => (
            <Grid item xs={12} sm={6} md={3} key={i}>
              <Skeleton variant="rectangular" height={120} />
            </Grid>
          ))}
        </Grid>
      </Box>
    )
  }

  // Error state
  if (error) {
    return (
      <Box sx={{ p: 3 }}>
        <Alert severity="error">
          Failed to load diagnostics: {error.message}
        </Alert>
      </Box>
    )
  }

  const summary = data?.summary

  return (
    <Box sx={{ p: 3, maxWidth: 1400, mx: 'auto' }}>
      {/* Header */}
      <Box
        sx={{
          display: 'flex',
          justifyContent: 'space-between',
          alignItems: 'center',
          mb: 3,
        }}
      >
        <Box>
          <Typography variant="h5" sx={{ fontWeight: 600, display: 'flex', alignItems: 'center', gap: 1 }}>
            <HealthAndSafetyIcon sx={{ color: 'primary.main' }} />
            Conversation Health
          </Typography>
          <Typography variant="body2" sx={{ color: 'text.secondary', mt: 0.5 }}>
            Analyze conversations for tool loops, errors, and performance issues
          </Typography>
        </Box>
        <Box sx={{ display: 'flex', gap: 1 }}>
          <GameTooltip title="Refresh">
            <IconButton onClick={() => refetch()} disabled={isFetching}>
              <RefreshIcon sx={{ animation: isFetching ? 'spin 1s linear infinite' : 'none' }} />
            </IconButton>
          </GameTooltip>
          <GameTooltip title="Export Markdown">
            <IconButton onClick={handleExportMarkdown}>
              <DownloadIcon />
            </IconButton>
          </GameTooltip>
          <GameTooltip title="Export JSON">
            <IconButton onClick={handleExportJson} disabled={!data}>
              <DownloadIcon sx={{ transform: 'scaleX(-1)' }} />
            </IconButton>
          </GameTooltip>
        </Box>
      </Box>

      {/* Summary Stats */}
      <Grid container spacing={2} sx={{ mb: 3 }}>
        {/* Health Score */}
        <Grid item xs={12} md={3}>
          <GameCard
            sx={{
              p: 3,
              display: 'flex',
              flexDirection: 'column',
              alignItems: 'center',
              height: '100%',
            }}
          >
            <HealthScoreGauge score={healthScore} />
            <Typography variant="body2" sx={{ color: 'text.secondary', mt: 2, textAlign: 'center' }}>
              {summary?.total_conversations || 0} conversations analyzed
            </Typography>
            {summary?.date_range?.earliest && (
              <Typography variant="caption" sx={{ color: 'text.secondary' }}>
                {new Date(summary.date_range.earliest).toLocaleDateString()} - {new Date(summary.date_range.latest || '').toLocaleDateString()}
              </Typography>
            )}
          </GameCard>
        </Grid>

        {/* Severity Breakdown */}
        <Grid item xs={12} md={9}>
          <GameCard sx={{ p: 3, height: '100%' }}>
            <Typography variant="subtitle1" sx={{ fontWeight: 600, mb: 2 }}>
              Issue Severity Breakdown
            </Typography>
            <Grid container spacing={2}>
              <Grid item xs={6} sm={3}>
                <SeverityCard
                  severity="critical"
                  count={summary?.critical_count || 0}
                  total={summary?.total_conversations || 1}
                  icon={<ErrorOutlineIcon />}
                />
              </Grid>
              <Grid item xs={6} sm={3}>
                <SeverityCard
                  severity="warning"
                  count={summary?.warning_count || 0}
                  total={summary?.total_conversations || 1}
                  icon={<WarningAmberIcon />}
                />
              </Grid>
              <Grid item xs={6} sm={3}>
                <SeverityCard
                  severity="info"
                  count={summary?.info_count || 0}
                  total={summary?.total_conversations || 1}
                  icon={<InfoOutlinedIcon />}
                />
              </Grid>
              <Grid item xs={6} sm={3}>
                <SeverityCard
                  severity="healthy"
                  count={(summary?.total_conversations || 0) - (summary?.conversations_with_issues || 0)}
                  total={summary?.total_conversations || 1}
                  icon={<CheckCircleOutlineIcon />}
                />
              </Grid>
            </Grid>
          </GameCard>
        </Grid>
      </Grid>

      {/* Charts Row */}
      <Grid container spacing={2} sx={{ mb: 3 }}>
        {/* Issues by Category */}
        <Grid item xs={12} md={6}>
          <GameCard sx={{ p: 3, height: 350 }}>
            <Typography variant="subtitle1" sx={{ fontWeight: 600, mb: 2 }}>
              Issues by Category
            </Typography>
            {categoryChartData ? (
              <Box sx={{ height: 260 }}>
                <DoughnutChart data={categoryChartData} title="" height={260} />
              </Box>
            ) : (
              <Box
                sx={{
                  height: 260,
                  display: 'flex',
                  alignItems: 'center',
                  justifyContent: 'center',
                }}
              >
                <Typography sx={{ color: 'text.secondary' }}>No issues detected</Typography>
              </Box>
            )}
          </GameCard>
        </Grid>

        {/* Issues by Agent */}
        <Grid item xs={12} md={6}>
          <GameCard sx={{ p: 3, height: 350 }}>
            <Typography variant="subtitle1" sx={{ fontWeight: 600, mb: 2 }}>
              Top Affected Agents
            </Typography>
            {agentChartData ? (
              <Box sx={{ height: 260 }}>
                <BarChart data={agentChartData} title="" height={260} />
              </Box>
            ) : (
              <Box
                sx={{
                  height: 260,
                  display: 'flex',
                  alignItems: 'center',
                  justifyContent: 'center',
                }}
              >
                <Typography sx={{ color: 'text.secondary' }}>No agent issues detected</Typography>
              </Box>
            )}
          </GameCard>
        </Grid>
      </Grid>

      {/* Tool Loop Indicators */}
      {summary?.top_repeated_tools && summary.top_repeated_tools.length > 0 && (
        <GameCard sx={{ p: 3, mb: 3 }}>
          <Typography variant="subtitle1" sx={{ fontWeight: 600, mb: 2, display: 'flex', alignItems: 'center', gap: 1 }}>
            <LoopIcon sx={{ color: 'warning.main' }} />
            Tool Loop Indicators
          </Typography>
          <Typography variant="body2" sx={{ color: 'text.secondary', mb: 2 }}>
            Tools called repeatedly across conversations (potential stuck loops)
          </Typography>
          <Box sx={{ display: 'flex', flexWrap: 'wrap', gap: 1 }}>
            {summary.top_repeated_tools.slice(0, 10).map(([tool, count]) => (
              <GameChip
                key={tool}
                icon={<BuildIcon sx={{ fontSize: 16 }} />}
                label={`${tool}: ${count} calls`}
                sx={{
                  bgcolor:
                    tool === 'search_available_tools' || tool === 'list_available_workflows'
                      ? 'rgba(244, 67, 54, 0.1)'
                      : 'rgba(255, 152, 0, 0.1)',
                  border: `1px solid ${
                    tool === 'search_available_tools' || tool === 'list_available_workflows'
                      ? '#f44336'
                      : '#ff9800'
                  }33`,
                }}
              />
            ))}
          </Box>
        </GameCard>
      )}

      {/* Filters */}
      <GameCard sx={{ p: 2, mb: 3 }}>
        <Box sx={{ display: 'flex', gap: 2, flexWrap: 'wrap', alignItems: 'center' }}>
          <FormControl size="small" sx={{ minWidth: 120 }}>
            <InputLabel>Limit</InputLabel>
            <Select
              value={limit}
              label="Limit"
              onChange={(e) => setLimit(Number(e.target.value))}
            >
              <MenuItem value={50}>50</MenuItem>
              <MenuItem value={100}>100</MenuItem>
              <MenuItem value={200}>200</MenuItem>
              <MenuItem value={500}>500</MenuItem>
            </Select>
          </FormControl>
          <TextField
            size="small"
            label="Filter by Agent"
            value={agentFilter}
            onChange={(e) => setAgentFilter(e.target.value)}
            sx={{ minWidth: 200 }}
          />
          <FormControl size="small" sx={{ minWidth: 150 }}>
            <InputLabel>Show</InputLabel>
            <Select
              value={showHealthy ? 'all' : 'issues'}
              label="Show"
              onChange={(e) => setShowHealthy(e.target.value === 'all')}
            >
              <MenuItem value="issues">Issues Only</MenuItem>
              <MenuItem value="all">All Conversations</MenuItem>
            </Select>
          </FormControl>
        </Box>
      </GameCard>

      {/* Conversation Issues Table */}
      <GameCard sx={{ p: 0, overflow: 'hidden' }}>
        <Box sx={{ p: 2, borderBottom: '1px solid rgba(255,255,255,0.1)' }}>
          <Typography variant="subtitle1" sx={{ fontWeight: 600, display: 'flex', alignItems: 'center', gap: 1 }}>
            <ChatIcon sx={{ color: 'primary.main' }} />
            Conversations with Issues ({filteredConversations.length})
          </Typography>
        </Box>
        {filteredConversations.length > 0 ? (
          <TableContainer sx={{ maxHeight: 500 }}>
            <Table stickyHeader size="small">
              <TableHead>
                <TableRow>
                  <TableCell padding="checkbox" />
                  <TableCell>Severity</TableCell>
                  <TableCell>Conversation</TableCell>
                  <TableCell>Agent</TableCell>
                  <TableCell align="center">Issues</TableCell>
                  <TableCell align="center">Tool Calls</TableCell>
                </TableRow>
              </TableHead>
              <TableBody>
                {filteredConversations.map((conv) => (
                  <IssueRow key={conv.conversation_id} conversation={conv} />
                ))}
              </TableBody>
            </Table>
          </TableContainer>
        ) : (
          <Box sx={{ p: 4, textAlign: 'center' }}>
            <CheckCircleOutlineIcon sx={{ fontSize: 48, color: 'success.main', mb: 1 }} />
            <Typography variant="h6" sx={{ color: 'success.main' }}>
              No Issues Detected
            </Typography>
            <Typography variant="body2" sx={{ color: 'text.secondary' }}>
              All analyzed conversations are healthy
            </Typography>
          </Box>
        )}
      </GameCard>

      {/* CSS for spinner animation */}
      <style>{`
        @keyframes spin {
          from { transform: rotate(0deg); }
          to { transform: rotate(360deg); }
        }
      `}</style>
    </Box>
  )
}

export default DiagnosticsView
