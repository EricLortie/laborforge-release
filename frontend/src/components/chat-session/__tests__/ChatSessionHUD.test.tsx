import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { ChatSessionHUD } from '../ChatSessionHUD'
import type { ChatSessionHUD as ChatSessionHUDPayload } from '../../../types/chatSessionHud'

const baseHud: ChatSessionHUDPayload = {
  schema_version: 1,
  queried_at: new Date().toISOString(),
  surface: 'public',
  context: {
    current_tokens: 1200,
    model_context_limit: 128000,
    usage_percentage: 0.94,
    tools_count: 3,
    file_count: 1,
    status: 'ok',
  },
  chat_quota: {
    policy: 'rate_limited',
    limit_per_hour: 20,
    limit_per_day: 200,
    remaining: 17,
    resets_at: null,
    rate_limited: false,
  },
  action_quota: null,
  agent: {
    health_status: 'healthy',
    health_reason: null,
    operating_mode: null,
    chat_policy: 'rate_limited',
  },
  capabilities: {
    show_context_meter: true,
    show_chat_quota: true,
    show_action_quota: false,
    show_operating_modes: false,
    show_presentation_modes: true,
    show_voice_controls: false,
    show_cost_metrics: false,
  },
  voice: {
    enabled: false,
    backend: null,
    active_mode: null,
    realtime_available: false,
    missing_requirements: [],
  },
  cost: null,
}

describe('ChatSessionHUD', () => {
  it('renders compact quota remaining', () => {
    render(<ChatSessionHUD hud={baseHud} variant="compact" />)
    expect(screen.getByTestId('chat-session-hud')).toBeInTheDocument()
    expect(screen.getByText('17/20')).toBeInTheDocument()
  })

  it('renders footer token line', () => {
    render(<ChatSessionHUD hud={baseHud} variant="footer" />)
    expect(screen.getByText(/1,200\/128,000 tokens/)).toBeInTheDocument()
  })

  it('shows unavailable footer when hud missing', () => {
    render(<ChatSessionHUD hud={null} variant="footer" />)
    expect(screen.getByText('Context estimate unavailable')).toBeInTheDocument()
  })
})
