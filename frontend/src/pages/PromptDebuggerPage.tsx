import React, { useEffect, useMemo, useState } from 'react'
import CopyIcon from '@mui/icons-material/ContentCopy'
import CompileIcon from '@mui/icons-material/PlayArrow'
import ScienceIcon from '@mui/icons-material/Science'
import ShieldIcon from '@mui/icons-material/Shield'
import ShuffleIcon from '@mui/icons-material/Shuffle'
import {
  Alert,
  Box,
  Button,
  Card,
  CardContent,
  CircularProgress,
  Divider,
  FormControl,
  FormControlLabel,
  InputLabel,
  LinearProgress,
  MenuItem,
  OutlinedInput,
  Select,
  Switch,
  Tab,
  Tabs,
  TextField,
  Typography
} from '@mui/material'
import { useQuery } from '@tanstack/react-query'
import { api } from '../api'
import { useEcosystem } from '../components/EcosystemProvider'
import { GameChip, GameTooltip } from '../components/game'

type Modality = 'text' | 'sidebar' | 'sms' | 'voice' | 'video'

type DebugEcosystem = {
  id: number
  name: string
  slug: string
  is_active: boolean
}

type DebugAgent = {
  id: number
  name: string
  slug: string
  provider: string | null
  model: string | null
  is_platform_agent: boolean
  response_format: string | null
}

function pickOne<T>(arr: T[]): T | null {
  if (!arr || arr.length === 0) return null
  const idx = Math.floor(Math.random() * arr.length)
  return arr[idx] ?? null
}

// Section display order and metadata for visual hierarchy
const SECTION_METADATA: Record<string, { label: string; protected: boolean; order: number }> = {
  modality_context: { label: 'Modality Context', protected: true, order: 1 },
  alerts: { label: 'Alerts', protected: true, order: 2 },
  audience_context: { label: 'Audience Context', protected: true, order: 3 },
  interaction_context: { label: 'Interaction Context', protected: true, order: 4 },
  security_context: { label: 'Security Context', protected: true, order: 5 },
  system_prompt: { label: 'System Prompt', protected: false, order: 6 },
  ecosystem_prompt: { label: 'Ecosystem Prompt', protected: false, order: 7 },
  ecosystem_resources: { label: 'Ecosystem Resources', protected: false, order: 8 },
  agent_instructions: { label: 'Agent Instructions', protected: false, order: 9 },
  behavior_guidelines: { label: 'Behavior Guidelines', protected: false, order: 10 },
  agent_capabilities: { label: 'Agent Capabilities', protected: false, order: 11 },
  // Stable memory — cache-eligible slice of institutional + high-importance
  // about-entity facts. Query-independent. Participates in prompt caching.
  memory_stable: { label: 'Stable Memory', protected: false, order: 12 },
  conversation_context: { label: 'Conversation Context', protected: false, order: 13 },
  // Turn-dynamic query-relevant memories for the active user message.
  memory_context: { label: 'Memory Context', protected: false, order: 14 },
  scratchpad: { label: 'Scratchpad', protected: false, order: 15 },
  tool_strategy: { label: 'Tool Strategy', protected: false, order: 16 },
  tool_descriptions: { label: 'Tool Descriptions', protected: false, order: 17 },
  structured_output_instructions: { label: 'Structured Output', protected: false, order: 18 },
}

interface TokenHierarchyViewProps {
  sectionTokenCounts: Record<string, number>
  totalBudget: number
  totalUsed: number
  truncatedSections: string[]
}

function TokenHierarchyView({ sectionTokenCounts, totalBudget, totalUsed, truncatedSections }: TokenHierarchyViewProps) {
  // Sort sections by their canonical order
  const sortedSections = Object.entries(sectionTokenCounts)
    .filter(([, count]) => count > 0)
    .sort(([a], [b]) => {
      const orderA = SECTION_METADATA[a]?.order ?? 999
      const orderB = SECTION_METADATA[b]?.order ?? 999
      return orderA - orderB
    })

  const maxCount = Math.max(...Object.values(sectionTokenCounts), 1)
  const budgetPct = totalBudget > 0 ? ((totalUsed / totalBudget) * 100).toFixed(1) : '0'

  return (
    <Box sx={{ p: 2 }}>
      {/* Overall budget summary */}
      <Box sx={{ mb: 3 }}>
        <Box sx={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', mb: 1 }}>
          <Typography variant="subtitle2">Total Token Budget</Typography>
          <Typography variant="body2" color="text.secondary">
            {totalUsed.toLocaleString()} / {totalBudget.toLocaleString()} tokens ({budgetPct}%)
          </Typography>
        </Box>
        <LinearProgress
          variant="determinate"
          value={Math.min((totalUsed / totalBudget) * 100, 100)}
          sx={{
            height: 12,
            borderRadius: 1,
            bgcolor: 'action.hover',
            '& .MuiLinearProgress-bar': {
              bgcolor: Number(budgetPct) > 90 ? 'warning.main' : Number(budgetPct) > 75 ? 'info.main' : 'success.main',
            },
          }}
        />
      </Box>

      {/* Legend */}
      <Box sx={{ display: 'flex', gap: 2, mb: 2, flexWrap: 'wrap' }}>
        <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.5 }}>
          <ShieldIcon fontSize="small" color="warning" />
          <Typography variant="caption">Protected (never truncated)</Typography>
        </Box>
        <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.5 }}>
          <Box sx={{ width: 12, height: 12, bgcolor: 'error.main', borderRadius: 0.5 }} />
          <Typography variant="caption">Truncated</Typography>
        </Box>
      </Box>

      {/* Section bars */}
      <Box sx={{ display: 'flex', flexDirection: 'column', gap: 1.5 }}>
        {sortedSections.map(([section, count]) => {
          const meta = SECTION_METADATA[section] || { label: section, protected: false, order: 999 }
          const isTruncated = truncatedSections.includes(section)
          const pctOfMax = (count / maxCount) * 100
          const pctOfBudget = totalBudget > 0 ? ((count / totalBudget) * 100).toFixed(1) : '0'

          return (
            <Box key={section}>
              <Box sx={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', mb: 0.5 }}>
                <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.5 }}>
                  {meta.protected && (
                    <GameTooltip title="Protected section - never truncated">
                      <ShieldIcon fontSize="small" color="warning" />
                    </GameTooltip>
                  )}
                  <Typography variant="body2" sx={{ fontWeight: isTruncated ? 600 : 400 }}>
                    {meta.label}
                  </Typography>
                  {isTruncated && (
                    <GameChip size="small" label="truncated" color="error" sx={{ ml: 1, height: 18 }} />
                  )}
                </Box>
                <Typography variant="caption" color="text.secondary">
                  {count.toLocaleString()} tokens ({pctOfBudget}%)
                </Typography>
              </Box>
              <Box
                sx={{
                  width: '100%',
                  height: 20,
                  bgcolor: 'action.hover',
                  borderRadius: 0.5,
                  overflow: 'hidden',
                }}
              >
                <Box
                  sx={{
                    width: `${pctOfMax}%`,
                    height: '100%',
                    bgcolor: isTruncated
                      ? 'error.main'
                      : meta.protected
                        ? 'warning.light'
                        : 'primary.main',
                    transition: 'width 0.3s ease',
                  }}
                />
              </Box>
            </Box>
          )
        })}
      </Box>

      {sortedSections.length === 0 && (
        <Alert severity="info">No section token data available. Compile a prompt to see the hierarchy.</Alert>
      )}
    </Box>
  )
}

// Tool Relevance View Component
interface ToolRelevanceRanking {
  tool_name: string
  relevance_score: number
  description_preview: string
  position: 'primacy' | 'middle' | 'recency'
}

interface ToolRelevanceViewProps {
  rankings: ToolRelevanceRanking[]
  rankingContext: string | null
}

function ToolRelevanceView({ rankings, rankingContext }: ToolRelevanceViewProps) {
  if (!rankings || rankings.length === 0) {
    return (
      <Box sx={{ p: 2 }}>
        <Alert severity="info">
          No tool relevance data available. Provide a user message to see how tools are ranked for that query.
        </Alert>
      </Box>
    )
  }

  const positionColors = {
    primacy: 'success.main',
    middle: 'grey.500',
    recency: 'info.main',
  }

  const positionLabels = {
    primacy: 'Start (highest attention)',
    middle: 'Middle',
    recency: 'End (recency boost)',
  }

  return (
    <Box sx={{ p: 2 }}>
      {/* Context info */}
      {rankingContext && (
        <Alert severity="info" sx={{ mb: 2 }}>
          <Typography variant="body2">
            <strong>Ranking context:</strong> "{rankingContext}"
          </Typography>
        </Alert>
      )}

      {/* Legend */}
      <Box sx={{ display: 'flex', gap: 2, mb: 2, flexWrap: 'wrap' }}>
        <Typography variant="subtitle2">Position Legend:</Typography>
        {Object.entries(positionLabels).map(([pos, label]) => (
          <Box key={pos} sx={{ display: 'flex', alignItems: 'center', gap: 0.5 }}>
            <Box sx={{ width: 12, height: 12, bgcolor: positionColors[pos as keyof typeof positionColors], borderRadius: 0.5 }} />
            <Typography variant="caption">{label}</Typography>
          </Box>
        ))}
      </Box>

      <Divider sx={{ mb: 2 }} />

      {/* Ranked tools */}
      <Box sx={{ display: 'flex', flexDirection: 'column', gap: 1.5 }}>
        {rankings.map((tool, idx) => (
          <Box
            key={tool.tool_name}
            sx={{
              p: 1.5,
              border: 1,
              borderColor: 'divider',
              borderRadius: 1,
              bgcolor: 'background.paper',
            }}
          >
            <Box sx={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', mb: 0.5 }}>
              <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
                <Typography variant="caption" color="text.secondary">
                  #{idx + 1}
                </Typography>
                <Typography variant="body2" sx={{ fontWeight: 500, fontFamily: 'monospace' }}>
                  {tool.tool_name}
                </Typography>
                <GameChip
                  size="small"
                  label={tool.position}
                  sx={{
                    bgcolor: positionColors[tool.position],
                    color: 'white',
                    height: 18,
                    fontSize: 10,
                  }}
                />
              </Box>
              <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
                <Typography variant="caption" color="text.secondary">
                  Score:
                </Typography>
                <LinearProgress
                  variant="determinate"
                  value={tool.relevance_score * 100}
                  sx={{
                    width: 60,
                    height: 8,
                    borderRadius: 1,
                    bgcolor: 'action.hover',
                    '& .MuiLinearProgress-bar': {
                      bgcolor: positionColors[tool.position],
                    },
                  }}
                />
                <Typography variant="body2" sx={{ fontWeight: 500, minWidth: 40 }}>
                  {(tool.relevance_score * 100).toFixed(0)}%
                </Typography>
              </Box>
            </Box>
            <Typography variant="caption" color="text.secondary">
              {tool.description_preview}
            </Typography>
          </Box>
        ))}
      </Box>

      {/* Summary stats */}
      <Box sx={{ mt: 2, p: 1.5, bgcolor: 'action.hover', borderRadius: 1 }}>
        <Typography variant="subtitle2" gutterBottom>
          Attention Optimization Summary
        </Typography>
        <Typography variant="body2" color="text.secondary">
          Based on "Lost in the Middle" research, tools are positioned to maximize LLM attention:
          high-relevance tools at start (primacy) and end (recency), others in middle.
        </Typography>
        <Box sx={{ display: 'flex', gap: 2, mt: 1 }}>
          <GameChip size="small" label={`Primacy: ${rankings.filter(r => r.position === 'primacy').length}`} color="success" variant="outlined" />
          <GameChip size="small" label={`Middle: ${rankings.filter(r => r.position === 'middle').length}`} variant="outlined" />
          <GameChip size="small" label={`Recency: ${rankings.filter(r => r.position === 'recency').length}`} color="info" variant="outlined" />
        </Box>
      </Box>
    </Box>
  )
}

// Bot Test Mode scenarios
const botTestScenarios = [
  { name: 'Basic Response', prompt: 'Hello Bot!', description: 'Test that Bot responds with "Bot" variations only' },
  { name: 'Tool Execution', prompt: 'Save a memory about this test session', description: 'Test tool use with Bot speech constraint' },
  { name: 'Escalation', prompt: 'I need help with a complex issue that requires admin attention', description: 'Test escalate_to_admin tool' },
  { name: 'Multi-turn', prompt: 'What can you do?', description: 'Test conversation flow and constraint adherence' },
]

export default function PromptDebuggerPage() {
  const { id: currentEcosystemId } = useEcosystem()

  const [tab, setTab] = useState<'messages' | 'sections' | 'tools' | 'policy' | 'budget' | 'hierarchy' | 'relevance'>('messages')
  const [selectedEcosystemId, setSelectedEcosystemId] = useState<number>(currentEcosystemId)
  const [selectedAgentId, setSelectedAgentId] = useState<number | ''>('')
  const [modality, setModality] = useState<Modality>('text')
  const [conversationId, setConversationId] = useState<string>('')
  const [userMessage, setUserMessage] = useState<string>('')
  const [includeMemory, setIncludeMemory] = useState<boolean>(false)
  const [selectedTools, setSelectedTools] = useState<string[]>([])

  const [compileResult, setCompileResult] = useState<any>(null)
  const [compileError, setCompileError] = useState<string | null>(null)
  const [isCompiling, setIsCompiling] = useState(false)
  const [isRandomizing, setIsRandomizing] = useState(false)
  const [botTestMode, setBotTestMode] = useState(false)
  const [selectedScenario, setSelectedScenario] = useState<number | null>(null)

  const ecosystemsQuery = useQuery({
    queryKey: ['prompt-debugger-ecosystems'],
    queryFn: async () => {
      const res = await api.get<{ ecosystems: DebugEcosystem[] }>('/api/prompts/debug/ecosystems')
      return res.data.ecosystems
    },
  })

  const agentsQuery = useQuery({
    queryKey: ['prompt-debugger-agents', selectedEcosystemId],
    queryFn: async () => {
      const res = await api.get<{ agents: DebugAgent[] }>(`/api/prompts/debug/agents?ecosystem_id=${selectedEcosystemId}`)
      return res.data.agents
    },
    enabled: !!selectedEcosystemId,
  })

  const availableToolNames = useMemo(() => {
    const toolNames: string[] = compileResult?.tools?.tool_names || []
    return toolNames.filter((t) => typeof t === 'string' && t.length > 0)
  }, [compileResult])

  // Handle Bot Test Mode toggle - auto-select Admin ecosystem and Bot agent
  useEffect(() => {
    if (botTestMode && ecosystemsQuery.data && agentsQuery.data) {
      // Find admin ecosystem
      const adminEco = ecosystemsQuery.data.find((e) => e.slug === 'admin')
      if (adminEco && selectedEcosystemId !== adminEco.id) {
        setSelectedEcosystemId(adminEco.id)
      }
    }
  }, [botTestMode, ecosystemsQuery.data])

  // Select Bot agent when admin ecosystem agents are loaded and in Bot Test Mode
  useEffect(() => {
    if (botTestMode && agentsQuery.data) {
      const botAgent = agentsQuery.data.find((a) => a.slug === 'bot')
      if (botAgent && selectedAgentId !== botAgent.id) {
        setSelectedAgentId(botAgent.id)
        setCompileResult(null)
      }
    }
  }, [botTestMode, agentsQuery.data])

  // Handle scenario selection
  const handleScenarioSelect = (index: number) => {
    setSelectedScenario(index)
    setUserMessage(botTestScenarios[index].prompt)
  }

  const handleCopy = async (text: string) => {
    try {
      await navigator.clipboard.writeText(text)
    } catch {
      // ignore
    }
  }

  const handleCompile = async () => {
    if (!selectedAgentId) {
      setCompileError('Select an agent first.')
      return
    }

    setIsCompiling(true)
    setCompileError(null)
    try {
      const payload: any = {
        ecosystem_id: selectedEcosystemId,
        agent_id: selectedAgentId,
        modality,
        include_memory: includeMemory,
      }
      const parsedConversationId = conversationId.trim() ? Number(conversationId.trim()) : null
      if (parsedConversationId) payload.conversation_id = parsedConversationId
      if (userMessage.trim()) payload.user_message = userMessage.trim()
      if (selectedTools.length > 0) payload.selected_tool_names = selectedTools

      const res = await api.post('/api/prompts/compile', payload)
      setCompileResult(res.data?.result)
      setTab('messages')
    } catch (e: any) {
      const detail = e?.response?.data?.detail || e?.message || 'Failed to compile prompt'
      setCompileError(String(detail))
      setCompileResult(null)
    } finally {
      setIsCompiling(false)
    }
  }

  const handleRandomize = async () => {
    if (isCompiling || isRandomizing) return

    setIsRandomizing(true)
    setCompileError(null)
    try {
      // 1) Pick a random ecosystem (prefer active)
      const ecosystems = (ecosystemsQuery.data || []) as DebugEcosystem[]
      if (!ecosystems.length) {
        setCompileError('No ecosystems available.')
        return
      }
      const active = ecosystems.filter((e) => e.is_active)
      const chosenEcosystem = pickOne(active.length ? active : ecosystems)
      if (!chosenEcosystem) {
        setCompileError('Failed to select an ecosystem.')
        return
      }

      // 2) Fetch agents for that ecosystem (do not rely on current agentsQuery state)
      const agentsRes = await api.get<{ agents: DebugAgent[] }>(`/api/prompts/debug/agents?ecosystem_id=${chosenEcosystem.id}`)
      const agents = agentsRes.data?.agents || []
      if (!agents.length) {
        setCompileError(`No agents found in ecosystem ${chosenEcosystem.slug}.`)
        return
      }
      const chosenAgent = pickOne(agents)
      if (!chosenAgent) {
        setCompileError('Failed to select an agent.')
        return
      }

      // 3) Pick a random modality (keep it simple, but still valid)
      const modalities: Modality[] = ['text', 'sidebar', 'sms', 'voice', 'video']
      const chosenModality = pickOne(modalities) || 'text'

      // 4) Compile once without tool filtering to discover the actual tool surface for that agent
      const firstCompilePayload: any = {
        ecosystem_id: chosenEcosystem.id,
        agent_id: chosenAgent.id,
        modality: chosenModality,
        include_memory: false,
      }
      const firstCompile = await api.post('/api/prompts/compile', firstCompilePayload)
      const firstResult = firstCompile.data?.result
      const toolNames: string[] = firstResult?.tools?.tool_names || []
      const validToolNames = toolNames.filter((t) => typeof t === 'string' && t.trim().length > 0)

      // 5) Pick a random tool from the discovered tool list (if none, keep it empty)
      const chosenTool = pickOne(validToolNames)
      const chosenTools = chosenTool ? [chosenTool] : []

      // 6) Now update UI state to reflect the chosen combo and recompile with the chosen tool filter
      setSelectedEcosystemId(chosenEcosystem.id)
      setSelectedAgentId(chosenAgent.id)
      setModality(chosenModality)
      setConversationId('')
      setUserMessage('')
      setIncludeMemory(false)
      setSelectedTools(chosenTools)

      const finalPayload: any = {
        ecosystem_id: chosenEcosystem.id,
        agent_id: chosenAgent.id,
        modality: chosenModality,
        include_memory: false,
      }
      if (chosenTools.length > 0) finalPayload.selected_tool_names = chosenTools
      const finalCompile = await api.post('/api/prompts/compile', finalPayload)
      setCompileResult(finalCompile.data?.result)
      setTab('messages')
    } catch (e: any) {
      const detail = e?.response?.data?.detail || e?.message || 'Failed to randomize'
      setCompileError(String(detail))
      setCompileResult(null)
    } finally {
      setIsRandomizing(false)
    }
  }

  const sectionsJson = useMemo(() => JSON.stringify({
    raw: compileResult?.sections_raw,
    budgeted: compileResult?.sections_budgeted,
  }, null, 2), [compileResult])
  const messagesJson = useMemo(() => JSON.stringify(compileResult?.final_messages || [], null, 2), [compileResult])
  const toolsJson = useMemo(() => JSON.stringify(compileResult?.tools || {}, null, 2), [compileResult])
  const policyJson = useMemo(() => JSON.stringify(compileResult?.tools?.tool_policy_explanation || {}, null, 2), [compileResult])
  const budgetJson = useMemo(() => JSON.stringify({
    resolved_provider: compileResult?.resolved_provider,
    resolved_model: compileResult?.resolved_model,
    history_window: compileResult?.history_window,
    truncated_sections: compileResult?.sections_budgeted?.truncated_sections,
    total_tokens: compileResult?.sections_budgeted?.total_tokens,
    budget_used_pct: compileResult?.sections_budgeted?.budget_used_pct,
  }, null, 2), [compileResult])
  const allJson = useMemo(() => {
    if (!compileResult) return ''
    const consolidated = {
      meta: {
        ecosystem_id: compileResult?.ecosystem_id,
        agent_id: compileResult?.agent_id,
        conversation_id: compileResult?.conversation_id,
        modality: compileResult?.modality,
        resolved_provider: compileResult?.resolved_provider,
        resolved_model: compileResult?.resolved_model,
        use_structured_output: compileResult?.use_structured_output,
      },
      analytics: compileResult?.analytics,
      history_window: compileResult?.history_window,
      final_messages: compileResult?.final_messages,
      sections: {
        raw: compileResult?.sections_raw,
        budgeted: compileResult?.sections_budgeted,
      },
      tools: compileResult?.tools,
    }
    return JSON.stringify(consolidated, null, 2)
  }, [compileResult])

  const analytics = compileResult?.analytics
  const costInfo = analytics?.llm_prompt_input_cost_usd
  const apInfo = analytics?.action_points

  const fmtMoney = (v: any) => {
    const n = typeof v === 'number' ? v : null
    if (n === null) return 'N/A'
    return `$${n.toFixed(6)}`
  }

  return (
    <Box sx={{ p: { xs: 2, md: 3 }, display: 'grid', gap: 2 }}>
      <Box sx={{ display: 'flex', alignItems: 'baseline', justifyContent: 'space-between', gap: 2, flexWrap: 'wrap' }}>
        <Box>
          <Typography variant="h5">Prompt Debugger</Typography>
          <Typography variant="body2" color="text.secondary">
            Compile-only view of the exact prompt/messages/tools payload sent to the LLM.
          </Typography>
        </Box>
        <Button
          variant="contained"
          size="large"
          startIcon={isCompiling ? <CircularProgress size={18} /> : <CompileIcon />}
          onClick={handleCompile}
          disabled={isCompiling}
          sx={{ minWidth: 180 }}
        >
          Compile
        </Button>
      </Box>
      <Box sx={{ display: 'flex', gap: 1, flexWrap: 'wrap', alignItems: 'center' }}>
        <Button
          variant="outlined"
          startIcon={isRandomizing ? <CircularProgress size={18} /> : <ShuffleIcon />}
          onClick={handleRandomize}
          disabled={isCompiling || isRandomizing || ecosystemsQuery.isLoading}
        >
          Randomize valid combo
        </Button>
        <Divider orientation="vertical" flexItem sx={{ mx: 1 }} />
        <FormControlLabel
          control={
            <Switch
              checked={botTestMode}
              onChange={(e) => {
                setBotTestMode(e.target.checked)
                if (!e.target.checked) {
                  setSelectedScenario(null)
                }
              }}
              color="secondary"
            />
          }
          label={
            <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.5 }}>
              <ScienceIcon fontSize="small" />
              <Typography variant="body2">Bot Test Mode</Typography>
            </Box>
          }
        />
      </Box>

      {/* Bot Test Mode Scenarios */}
      {botTestMode && (
        <Card sx={{ bgcolor: 'action.hover' }}>
          <CardContent sx={{ py: 1.5, '&:last-child': { pb: 1.5 } }}>
            <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, mb: 1 }}>
              <ScienceIcon fontSize="small" color="secondary" />
              <Typography variant="subtitle2" color="secondary">
                Bot Test Scenarios
              </Typography>
              <GameChip size="small" label="Admin → Bot" variant="outlined" />
            </Box>
            <Box sx={{ display: 'flex', gap: 1, flexWrap: 'wrap' }}>
              {botTestScenarios.map((scenario, idx) => (
                <GameChip
                  key={idx}
                  label={scenario.name}
                  onClick={() => handleScenarioSelect(idx)}
                  color={selectedScenario === idx ? 'secondary' : 'default'}
                  variant={selectedScenario === idx ? 'filled' : 'outlined'}
                  title={scenario.description}
                  sx={{ cursor: 'pointer' }}
                />
              ))}
            </Box>
            {selectedScenario !== null && (
              <Typography variant="caption" color="text.secondary" sx={{ mt: 1, display: 'block' }}>
                {botTestScenarios[selectedScenario].description}
              </Typography>
            )}
          </CardContent>
        </Card>
      )}

      {compileError && <Alert severity="error">{compileError}</Alert>}

      <Box sx={{ display: 'grid', gridTemplateColumns: { xs: '1fr', lg: '420px 1fr' }, gap: 2, alignItems: 'start' }}>
        <Card>
          <CardContent sx={{ display: 'grid', gap: 2 }}>
            <Typography variant="subtitle1">Inputs</Typography>

            <FormControl fullWidth size="small">
              <InputLabel>Ecosystem</InputLabel>
              <Select
                label="Ecosystem"
                value={selectedEcosystemId}
                onChange={(e) => {
                  const next = Number(e.target.value)
                  setSelectedEcosystemId(next)
                  setSelectedAgentId('')
                  setSelectedTools([])
                  setCompileResult(null)
                }}
              >
                {(ecosystemsQuery.data || []).map((eco) => (
                  <MenuItem key={eco.id} value={eco.id}>
                    {eco.id}: {eco.slug} ({eco.name})
                    {!eco.is_active ? <GameChip size="small" label="inactive" sx={{ ml: 1 }} /> : null}
                  </MenuItem>
                ))}
              </Select>
            </FormControl>

            <FormControl fullWidth size="small" disabled={agentsQuery.isLoading || !selectedEcosystemId}>
              <InputLabel>Agent</InputLabel>
              <Select
                label="Agent"
                value={selectedAgentId}
                onChange={(e) => {
                  const next = Number(e.target.value)
                  setSelectedAgentId(next)
                  setSelectedTools([])
                  setCompileResult(null)
                }}
              >
                {(agentsQuery.data || []).map((a) => (
                  <MenuItem key={a.id} value={a.id}>
                    {a.id}: {a.slug} ({a.name})
                  </MenuItem>
                ))}
              </Select>
            </FormControl>

            <FormControl fullWidth size="small">
              <InputLabel>Modality</InputLabel>
              <Select label="Modality" value={modality} onChange={(e) => setModality(e.target.value as Modality)}>
                <MenuItem value="text">text</MenuItem>
                <MenuItem value="sidebar">sidebar</MenuItem>
                <MenuItem value="sms">sms</MenuItem>
                <MenuItem value="voice">voice</MenuItem>
                <MenuItem value="video">video</MenuItem>
              </Select>
            </FormControl>

            <TextField
              label="Conversation ID (optional)"
              size="small"
              value={conversationId}
              onChange={(e) => setConversationId(e.target.value)}
              placeholder="e.g. 123"
            />

            <TextField
              label="User message (optional)"
              size="small"
              value={userMessage}
              onChange={(e) => setUserMessage(e.target.value)}
              placeholder="Used for tool-summary relevance and memory search (if enabled)"
              multiline
              minRows={3}
            />

            <FormControl fullWidth size="small" disabled={!compileResult}>
              <InputLabel>Selected tools (optional)</InputLabel>
              <Select
                multiple
                value={selectedTools}
                onChange={(e) => setSelectedTools(e.target.value as string[])}
                input={<OutlinedInput label="Selected tools (optional)" />}
                renderValue={(selected) => {
                  const arr = selected as string[]
                  const prefix = arr.slice(0, 3).join(', ')
                  return prefix + (arr.length > 3 ? '...' : '')
                }}
              >
                {availableToolNames.map((name) => (
                  <MenuItem key={name} value={name}>
                    {name}
                  </MenuItem>
                ))}
              </Select>
              <Typography variant="caption" color="text.secondary" sx={{ mt: 0.5 }}>
                Compile once to discover available tools, then recompile with a filtered set.
              </Typography>
            </FormControl>

            <Button
              variant={includeMemory ? 'contained' : 'outlined'}
              color={includeMemory ? 'warning' : 'inherit'}
              onClick={() => setIncludeMemory((v) => !v)}
              size="small"
              sx={{ justifySelf: 'start' }}
            >
              {includeMemory ? 'Memory: ON' : 'Memory: OFF'}
            </Button>

            {ecosystemsQuery.isLoading && <Alert severity="info">Loading ecosystems…</Alert>}
            {ecosystemsQuery.error && <Alert severity="error">Failed to load ecosystems</Alert>}
            {agentsQuery.isLoading && <Alert severity="info">Loading agents…</Alert>}
            {agentsQuery.error && <Alert severity="error">Failed to load agents</Alert>}
          </CardContent>
        </Card>

        <Card>
          <CardContent sx={{ display: 'grid', gap: 1 }}>
            <Box sx={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 2 }}>
              <Typography variant="subtitle1">Output</Typography>
              <Box sx={{ display: 'flex', gap: 1 }}>
                <Button
                  size="small"
                  variant="outlined"
                  startIcon={<CopyIcon />}
                  onClick={() => handleCopy(
                    tab === 'messages' ? messagesJson :
                      tab === 'sections' ? sectionsJson :
                        tab === 'tools' ? toolsJson :
                          tab === 'policy' ? policyJson :
                          budgetJson
                  )}
                  disabled={!compileResult}
                >
                  Copy
                </Button>
                <Button
                  size="small"
                  variant="outlined"
                  startIcon={<CopyIcon />}
                  onClick={() => handleCopy(allJson)}
                  disabled={!compileResult}
                >
                  Copy all
                </Button>
              </Box>
            </Box>

            {/* Analytics strip */}
            {compileResult ? (
              <Box sx={{ display: 'flex', gap: 1, flexWrap: 'wrap', alignItems: 'center' }}>
                <GameChip size="small" label={`Provider: ${compileResult?.resolved_provider || 'unknown'}`} />
                <GameChip size="small" label={`Model: ${compileResult?.resolved_model || 'unknown'}`} />
                <GameChip size="small" label={`Modality: ${compileResult?.modality || 'text'}`} />
                <GameChip size="small" label={`Tokens: ${analytics?.prompt_tokens ?? 'N/A'}`} />
                <GameChip size="small" label={`Budget: ${typeof analytics?.budget_used_pct === 'number' ? analytics.budget_used_pct.toFixed(1) + '%' : 'N/A'}`} />
                <GameChip size="small" label={`Truncations: ${analytics?.truncated_sections_count ?? 0}`} />
                <GameChip size="small" label={`Tools: ${analytics?.tools_count ?? 0}`} />
                <GameChip size="small" label={`Msgs: ${analytics?.messages_sent ?? 0}/${analytics?.messages_total ?? 0}`} />
                <GameChip
                  size="small"
                  label={`Prompt cost: ${costInfo?.status === 'known' ? fmtMoney(costInfo?.cost_usd) : 'N/A'}`}
                  variant={costInfo?.status === 'known' ? 'filled' : 'outlined'}
                />
                <GameChip
                  size="small"
                  label={`AP msg: ${apInfo?.message?.cost ?? 'N/A'}`}
                  variant={typeof apInfo?.message?.cost === 'number' ? 'filled' : 'outlined'}
                />
                {apInfo?.mcp_call ? (
                  <GameChip
                    size="small"
                    label={`AP tool: ${apInfo?.mcp_call?.cost ?? 'N/A'}`}
                    variant={typeof apInfo?.mcp_call?.cost === 'number' ? 'filled' : 'outlined'}
                  />
                ) : null}
              </Box>
            ) : null}

            <Tabs
              value={tab}
              onChange={(_, v) => setTab(v)}
              variant="scrollable"
              allowScrollButtonsMobile
              sx={{ borderBottom: 1, borderColor: 'divider' }}
            >
              <Tab value="messages" label="Final messages" />
              <Tab value="sections" label="Sections" />
              <Tab value="tools" label="Tools" />
              <Tab value="policy" label="Tool policy" />
              <Tab value="budget" label="Budget" />
              <Tab value="hierarchy" label="Token Hierarchy" />
              <Tab value="relevance" label="Tool Relevance" />
            </Tabs>

            <Divider />

            {!compileResult ? (
              <Alert severity="info">Compile to see the final payload.</Alert>
            ) : tab === 'hierarchy' ? (
              <TokenHierarchyView
                sectionTokenCounts={compileResult?.sections_budgeted?.section_token_counts || {}}
                totalBudget={compileResult?.sections_budgeted?.total_budget || 0}
                totalUsed={compileResult?.sections_budgeted?.total_tokens || 0}
                truncatedSections={compileResult?.sections_budgeted?.truncated_sections || []}
              />
            ) : tab === 'relevance' ? (
              <ToolRelevanceView
                rankings={compileResult?.tools?.relevance_rankings || []}
                rankingContext={compileResult?.tools?.ranking_context || null}
              />
            ) : (
              <Box
                component="pre"
                sx={{
                  m: 0,
                  p: 2,
                  bgcolor: 'background.default',
                  color: 'text.primary',
                  borderRadius: 1,
                  border: 1,
                  borderColor: 'divider',
                  overflow: 'auto',
                  maxHeight: '70vh',
                  fontSize: 12,
                  fontFamily: 'monospace',
                  whiteSpace: 'pre-wrap',
                  wordBreak: 'break-word',
                }}
              >
                {tab === 'messages'
                  ? messagesJson
                  : tab === 'sections'
                    ? sectionsJson
                    : tab === 'tools'
                      ? toolsJson
                      : tab === 'policy'
                        ? policyJson
                        : budgetJson}
              </Box>
            )}
          </CardContent>
        </Card>
      </Box>
    </Box>
  )
}

