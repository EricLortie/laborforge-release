import React from 'react'
import {
  Autocomplete,
  Box,
  TextField,
  Typography
} from '@mui/material'
import { useQuery } from '@tanstack/react-query'
import { getAgents, getProviders } from '../api'
import { GameChip } from './game'

export interface AgentSelectorProps {
  value?: number
  onChange: (agentId: number | undefined) => void
  ecosystemId?: number
  label?: string
  placeholder?: string
  allowClear?: boolean
  fullWidth?: boolean
  size?: 'small' | 'medium'
  disabled?: boolean
  // Filtering & sorting
  filterQuery?: string
  enabledOnly?: boolean
  includeSystem?: boolean
  includeCustom?: boolean
  includePrimary?: boolean
  excludeSlugs?: string[]
  providerFilter?: string[]
  toolFilter?: string[]
  primaryAgentId?: number
  sortBy?: 'id' | 'name' | 'created_at'
  sortDir?: 'asc' | 'desc'
}

export default function AgentSelector({
  value,
  onChange,
  ecosystemId,
  label = 'Select Agent',
  placeholder = 'Search agents…',
  allowClear = true,
  fullWidth = false,
  size = 'medium',
  disabled = false,
  filterQuery,
  enabledOnly,
  includeSystem,
  includeCustom,
  includePrimary,
  excludeSlugs,
  providerFilter,
  toolFilter,
  primaryAgentId,
  sortBy = 'id',
  sortDir = 'asc'
}: AgentSelectorProps) {
  const { data: agents = [], isLoading } = useQuery({
    queryKey: ['agents', ecosystemId],
    queryFn: () => getAgents().then(r => r.data),
    enabled: !!ecosystemId
  })
  // Active providers
  const { data: providersResp } = useQuery({
    queryKey: ['providers', ecosystemId],
    queryFn: () => getProviders().then(r => r.data)
  })
  const activeProviders = React.useMemo(() => {
    if (!providersResp) return new Set<string>()
    return new Set(Object.keys(providersResp).filter((p) => providersResp[p]?.enabled !== false))
  }, [providersResp])

  // External agent providers that are not LLM providers (should always be allowed)
  const EXTERNAL_AGENT_PROVIDERS = new Set(['openclaw', 'elevenlabs', 'federation', 'vertex_ai', 'bedrock', 'azure_ai'])

  const filteredAgents = React.useMemo(() => {
    let list = (agents as any[])

    // Always filter out disabled agents
    list = list.filter(a => a.enabled !== false)

    // Explicit excludes (e.g., background-only agents like Curator from chat pickers)
    if (excludeSlugs && excludeSlugs.length) {
      const exclude = new Set(excludeSlugs.map((s) => String(s).toLowerCase()))
      list = list.filter((a) => !exclude.has(String(a?.slug || '').toLowerCase()))
    }

    // Only active providers (but allow external agent providers which aren't LLM providers)
    if (activeProviders.size) list = list.filter(a => !a.provider || activeProviders.has(a.provider) || EXTERNAL_AGENT_PROVIDERS.has(a.provider))
    // Provider filter from panel
    if (providerFilter && providerFilter.length) list = list.filter(a => !a.provider || providerFilter.includes(a.provider))
    // Tools filter (any match)
    if (toolFilter && toolFilter.length) list = list.filter(a => Array.isArray(a.tools) && a.tools.some((t: string) => toolFilter.includes(t)))
    // Status/system/custom/primary (additional filters if props are set)
    if (enabledOnly) list = list.filter(a => a.enabled)
    if (includeSystem === true && includeCustom === false) list = list.filter(a => a.is_platform_agent)
    if (includeCustom === true && includeSystem === false) list = list.filter(a => !a.is_platform_agent)
    if (includePrimary) list = list.filter(a => primaryAgentId && a.id === primaryAgentId)
    // Text filter
    if (filterQuery && filterQuery.trim().length) {
      const q = filterQuery.trim().toLowerCase()
      list = list.filter(a => (a.name || '').toLowerCase().includes(q) || (a.slug || '').toLowerCase().includes(q))
    }
    // Sorting
    const factor = sortDir === 'asc' ? 1 : -1
    list = list.slice().sort((a, b) => {
      if (sortBy === 'name') return factor * String(a.name || '').localeCompare(String(b.name || ''))
      if (sortBy === 'created_at') return factor * (new Date(a.created_at || 0).getTime() - new Date(b.created_at || 0).getTime())
      return factor * ((a.id || 0) - (b.id || 0))
    })
    return list
  }, [agents, activeProviders, excludeSlugs, providerFilter, toolFilter, enabledOnly, includeSystem, includeCustom, includePrimary, primaryAgentId, filterQuery, sortBy, sortDir])

  const selected = agents.find(a => a.id === value) || null

  return (
    <Autocomplete
      sx={{ minWidth: 300, ...(fullWidth ? { width: '100%' } : {}) }}
      options={filteredAgents}
      value={filteredAgents.find(a => a.id === value) || null}
      loading={isLoading}
      disabled={disabled}
      onChange={(_, agent) => onChange(agent ? agent.id : undefined)}
      getOptionLabel={(a: any) => a?.name ?? ''}
      isOptionEqualToValue={(a: any, v: any) => a.id === v.id}
      renderInput={(params) => (
        <TextField {...params} label={label} placeholder={placeholder} size={size} />
      )}
      renderOption={(props, option: any) => (
        <Box 
          component="li" 
          {...props} 
          key={option.id} 
          sx={{ 
            display: 'flex', 
            flexDirection: 'column', 
            alignItems: 'flex-start',
            gap: 0.5,
            py: 1.5
          }}
        >
          <Typography variant="body1" sx={{ fontWeight: 500 }}>
            {option.name}
          </Typography>
          <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.5, flexWrap: 'wrap' }}>
            {option.is_platform_agent && (
              <GameChip label="Platform" size="small" color="primary" variant="outlined" sx={{ height: 20 }} />
            )}
            {primaryAgentId === option.id && (
              <GameChip label="Primary" size="small" color="primary" variant="filled" sx={{ height: 20 }} />
            )}
            {!option.enabled && (
              <GameChip label="Disabled" size="small" color="default" variant="outlined" sx={{ height: 20 }} />
            )}
            {option.provider && option.model && (
              <Typography variant="caption" color="text.secondary" sx={{ ml: option.is_platform_agent ? 0 : 0 }}>
                {option.provider} · {option.model}
              </Typography>
            )}
          </Box>
        </Box>
      )}
      ListboxProps={{
        sx: {
          '& .MuiAutocomplete-option': {
            minHeight: 'auto'
          }
        }
      }}
      clearOnEscape={allowClear}
      disableClearable={!allowClear}
    />
  )
}

