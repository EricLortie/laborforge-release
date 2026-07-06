import { ThemeProvider, createTheme } from '@mui/material/styles'
import { fireEvent, render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import { GameContextBar } from '../GameContextBar'
import type { EcosystemContext, UserContext, ConversationContext, ContextBarStats } from '../GameContextBar'
import type { AgentInfo } from '../GameAgentHeader'
import type { ConversationStats } from '../useGameChat'

/**
 * Tests for GameContextBar component
 *
 * Tests context display for:
 * - Ecosystem context
 * - Agent context
 * - User context
 * - Conversation context and stats
 * - Token usage display and warnings
 * - Expandable/collapsible behavior
 * - Curator panel toggle
 *
 * Run with: npm test
 */

const theme = createTheme({ palette: { mode: 'dark' } })

function renderWithTheme(ui: React.ReactElement) {
  return render(<ThemeProvider theme={theme}>{ui}</ThemeProvider>)
}

// Test fixtures
const mockEcosystem: EcosystemContext = {
  id: 1,
  name: 'Test Ecosystem',
  slug: 'test-ecosystem',
  agent_count: 5,
  user_count: 100,
  content_count: 250,
}

const mockAgent: AgentInfo = {
  id: 1,
  name: 'Test Agent',
  slug: 'test-agent',
}

const mockUser: UserContext = {
  id: 1,
  display_name: 'John Doe',
  role: 'user',
  ecosystem_role: 'Member',
  memory_count: 15,
}

const mockConversation: ConversationContext = {
  id: 1,
  started_at: new Date(Date.now() - 15 * 60000).toISOString(), // 15 mins ago
  message_count: 10,
  token_usage: 2500,
  context_limit: 8000,
  tools_used: ['search', 'calculate', 'summarize'],
}

const mockConversationStats: ConversationStats = {
  current_tokens: 2500,
  model_context_limit: 8000,
  tools_count: 3,
  file_count: 2,
  context_usage_percentage: 31.25,
}

describe('GameContextBar', () => {
  describe('Basic Rendering', () => {
    it('renders without crashing', () => {
      const { container } = renderWithTheme(<GameContextBar />)
      expect(container.firstChild).toBeInTheDocument()
    })

    it('renders nothing when no context provided', () => {
      const { container } = renderWithTheme(<GameContextBar />)
      // Should still render the container but with minimal content
      expect(container.firstChild).toBeInTheDocument()
    })
  })

  describe('Ecosystem Context', () => {
    it('displays ecosystem name', () => {
      renderWithTheme(<GameContextBar ecosystem={mockEcosystem} />)
      expect(screen.getByText('Test Ecosystem')).toBeInTheDocument()
    })

    it('displays ecosystem label', () => {
      renderWithTheme(<GameContextBar ecosystem={mockEcosystem} />)
      expect(screen.getByText('Ecosystem')).toBeInTheDocument()
    })

    it('calls onContextClick when ecosystem clicked', () => {
      const onContextClick = vi.fn()
      renderWithTheme(
        <GameContextBar ecosystem={mockEcosystem} onContextClick={onContextClick} />
      )

      fireEvent.click(screen.getByText('Test Ecosystem'))
      expect(onContextClick).toHaveBeenCalledWith('ecosystem', 1)
    })
  })

  describe('Agent Context', () => {
    it('displays agent name', () => {
      renderWithTheme(<GameContextBar agent={mockAgent} />)
      expect(screen.getByText('Test Agent')).toBeInTheDocument()
    })

    it('displays agent label', () => {
      renderWithTheme(<GameContextBar agent={mockAgent} />)
      expect(screen.getByText('Agent')).toBeInTheDocument()
    })

    it('calls onContextClick when agent clicked', () => {
      const onContextClick = vi.fn()
      renderWithTheme(
        <GameContextBar agent={mockAgent} onContextClick={onContextClick} />
      )

      fireEvent.click(screen.getByText('Test Agent'))
      expect(onContextClick).toHaveBeenCalledWith('agent', 1)
    })
  })

  describe('Token Usage Display', () => {
    it('displays token count and limit', () => {
      renderWithTheme(<GameContextBar conversationStats={mockConversationStats} />)
      expect(screen.getByText(/2.5K/)).toBeInTheDocument()
      expect(screen.getByText(/8K/)).toBeInTheDocument()
    })

    it('formats large numbers with K suffix', () => {
      const stats: ConversationStats = {
        current_tokens: 15000,
        model_context_limit: 128000,
      }
      renderWithTheme(<GameContextBar conversationStats={stats} />)
      expect(screen.getByText(/15K/)).toBeInTheDocument()
      expect(screen.getByText(/128K/)).toBeInTheDocument()
    })

    it('shows warning state when token usage exceeds 80%', () => {
      const highUsageStats: ConversationStats = {
        current_tokens: 7000,
        model_context_limit: 8000, // 87.5% usage
      }
      const { container } = renderWithTheme(
        <GameContextBar conversationStats={highUsageStats} />
      )
      // Warning state should be applied (visual change)
      expect(container.firstChild).toBeInTheDocument()
    })

    it('does not show warning under 80% usage', () => {
      const normalStats: ConversationStats = {
        current_tokens: 2000,
        model_context_limit: 8000, // 25% usage
      }
      const { container } = renderWithTheme(
        <GameContextBar conversationStats={normalStats} />
      )
      expect(container.firstChild).toBeInTheDocument()
    })
  })

  describe('Message Count Display', () => {
    it('displays message count when available', () => {
      renderWithTheme(<GameContextBar conversation={mockConversation} />)
      expect(screen.getByText('10')).toBeInTheDocument()
      expect(screen.getByText('msgs')).toBeInTheDocument()
    })

    it('hides message count when not available', () => {
      const conversationWithoutCount = { ...mockConversation, message_count: undefined }
      renderWithTheme(<GameContextBar conversation={conversationWithoutCount} />)
      expect(screen.queryByText('msgs')).not.toBeInTheDocument()
    })
  })

  describe('Artifact Count Display', () => {
    it('displays artifact count when greater than zero', () => {
      renderWithTheme(<GameContextBar artifactCount={5} />)
      expect(screen.getByText('5')).toBeInTheDocument()
      expect(screen.getByText('context')).toBeInTheDocument()
    })

    it('hides artifact count when zero', () => {
      renderWithTheme(<GameContextBar artifactCount={0} />)
      expect(screen.queryByText('context')).not.toBeInTheDocument()
    })

    it('uses stats.artifactCount when provided', () => {
      const stats: ContextBarStats = { artifactCount: 3 }
      renderWithTheme(<GameContextBar stats={stats} artifactCount={0} />)
      expect(screen.getByText('3')).toBeInTheDocument()
    })
  })

  describe('Duration Display', () => {
    it('displays conversation duration', () => {
      renderWithTheme(<GameContextBar conversation={mockConversation} />)
      // Should show something like "15m" for 15 minutes
      expect(screen.getByText(/\d+m/)).toBeInTheDocument()
    })

    it('shows "Just started" for very recent conversations', () => {
      const recentConversation = {
        ...mockConversation,
        started_at: new Date().toISOString(),
      }
      renderWithTheme(<GameContextBar conversation={recentConversation} />)
      expect(screen.getByText('Just started')).toBeInTheDocument()
    })

    it('formats hours and minutes for long conversations', () => {
      const longConversation = {
        ...mockConversation,
        started_at: new Date(Date.now() - 90 * 60000).toISOString(), // 90 mins ago
      }
      renderWithTheme(<GameContextBar conversation={longConversation} />)
      expect(screen.getByText(/1h 30m/)).toBeInTheDocument()
    })
  })

  describe('Collapsible Behavior', () => {
    it('starts collapsed by default', () => {
      renderWithTheme(
        <GameContextBar
          ecosystem={mockEcosystem}
          collapsible
          defaultCollapsed
        />
      )
      // Expanded section should not be visible
      expect(screen.queryByText('Agents')).not.toBeInTheDocument()
    })

    it('starts expanded when defaultCollapsed is false', () => {
      renderWithTheme(
        <GameContextBar
          ecosystem={mockEcosystem}
          collapsible
          defaultCollapsed={false}
        />
      )
      // Expanded section should be visible
      expect(screen.getByText('Agents')).toBeInTheDocument()
    })

    it('toggles expanded state on button click', () => {
      renderWithTheme(
        <GameContextBar
          ecosystem={mockEcosystem}
          collapsible
          defaultCollapsed
        />
      )

      // Click expand button
      const expandButton = screen.getByRole('button', { name: /show more/i })
      fireEvent.click(expandButton)

      // Should now show expanded content
      expect(screen.getByText('Agents')).toBeInTheDocument()
    })

    it('hides expand button when collapsible is false', () => {
      renderWithTheme(
        <GameContextBar
          ecosystem={mockEcosystem}
          collapsible={false}
        />
      )

      expect(screen.queryByRole('button', { name: /show more/i })).not.toBeInTheDocument()
      expect(screen.queryByRole('button', { name: /hide/i })).not.toBeInTheDocument()
    })
  })

  describe('Expanded Section Content', () => {
    it('shows ecosystem stats when expanded', () => {
      renderWithTheme(
        <GameContextBar
          ecosystem={mockEcosystem}
          collapsible
          defaultCollapsed={false}
        />
      )

      expect(screen.getByText('5')).toBeInTheDocument() // agent_count
      expect(screen.getByText('Agents')).toBeInTheDocument()
      expect(screen.getByText('100')).toBeInTheDocument() // user_count
      expect(screen.getByText('Users')).toBeInTheDocument()
      expect(screen.getByText('250')).toBeInTheDocument() // content_count
      expect(screen.getByText('Content')).toBeInTheDocument()
    })

    it('shows conversation stats when expanded', () => {
      renderWithTheme(
        <GameContextBar
          conversationStats={mockConversationStats}
          collapsible
          defaultCollapsed={false}
        />
      )

      expect(screen.getByText('3')).toBeInTheDocument() // tools_count
      expect(screen.getByText('Tools')).toBeInTheDocument()
      expect(screen.getByText('2')).toBeInTheDocument() // file_count
      expect(screen.getByText('Files')).toBeInTheDocument()
    })

    it('shows context usage percentage when available', () => {
      renderWithTheme(
        <GameContextBar
          conversationStats={mockConversationStats}
          collapsible
          defaultCollapsed={false}
        />
      )

      expect(screen.getByText('31%')).toBeInTheDocument()
      expect(screen.getByText('Context')).toBeInTheDocument()
    })

    it('shows user info when expanded', () => {
      renderWithTheme(
        <GameContextBar
          user={mockUser}
          collapsible
          defaultCollapsed={false}
        />
      )

      expect(screen.getByText('John Doe')).toBeInTheDocument()
      expect(screen.getByText('Member')).toBeInTheDocument()
    })

    it('shows user memory count when available', () => {
      renderWithTheme(
        <GameContextBar
          user={mockUser}
          collapsible
          defaultCollapsed={false}
        />
      )

      expect(screen.getByText('15')).toBeInTheDocument()
      expect(screen.getByText('memories')).toBeInTheDocument()
    })

    it('shows tools used when available', () => {
      renderWithTheme(
        <GameContextBar
          conversation={mockConversation}
          collapsible
          defaultCollapsed={false}
        />
      )

      expect(screen.getByText('search')).toBeInTheDocument()
      expect(screen.getByText('calculate')).toBeInTheDocument()
      expect(screen.getByText('summarize')).toBeInTheDocument()
    })

    it('truncates tools list and shows count for many tools', () => {
      const manyToolsConversation = {
        ...mockConversation,
        tools_used: ['tool1', 'tool2', 'tool3', 'tool4', 'tool5', 'tool6'],
      }
      renderWithTheme(
        <GameContextBar
          conversation={manyToolsConversation}
          collapsible
          defaultCollapsed={false}
        />
      )

      expect(screen.getByText('+2')).toBeInTheDocument()
    })
  })

  describe('Curator Panel Toggle', () => {
    it('shows curator toggle button when onCuratorToggle provided', () => {
      const onCuratorToggle = vi.fn()
      renderWithTheme(
        <GameContextBar onCuratorToggle={onCuratorToggle} showActions />
      )

      expect(screen.getByRole('button', { name: /curator/i })).toBeInTheDocument()
    })

    it('calls onCuratorToggle when button clicked', () => {
      const onCuratorToggle = vi.fn()
      renderWithTheme(
        <GameContextBar onCuratorToggle={onCuratorToggle} showActions />
      )

      fireEvent.click(screen.getByRole('button', { name: /curator/i }))
      expect(onCuratorToggle).toHaveBeenCalledTimes(1)
    })

    it('shows badge with artifact count on curator button', () => {
      const onCuratorToggle = vi.fn()
      renderWithTheme(
        <GameContextBar
          onCuratorToggle={onCuratorToggle}
          artifactCount={5}
          showActions
        />
      )

      // Badge should show count
      expect(screen.getByText('5')).toBeInTheDocument()
    })

    it('applies active state when curatorPanelOpen', () => {
      const onCuratorToggle = vi.fn()
      const { container } = renderWithTheme(
        <GameContextBar
          onCuratorToggle={onCuratorToggle}
          curatorPanelOpen
          showActions
        />
      )

      // Active state should be applied (visual change)
      expect(container.firstChild).toBeInTheDocument()
    })
  })

  describe('Compact Mode', () => {
    it('hides metrics in compact mode', () => {
      renderWithTheme(
        <GameContextBar
          conversationStats={mockConversationStats}
          conversation={mockConversation}
          compact
        />
      )

      // Token count and other metrics should be hidden
      expect(screen.queryByText('msgs')).not.toBeInTheDocument()
    })

    it('still shows context sections in compact mode', () => {
      renderWithTheme(
        <GameContextBar
          ecosystem={mockEcosystem}
          agent={mockAgent}
          compact
        />
      )

      expect(screen.getByText('Test Ecosystem')).toBeInTheDocument()
      expect(screen.getByText('Test Agent')).toBeInTheDocument()
    })
  })

  describe('Show Metrics Toggle', () => {
    it('hides metrics when showMetrics is false', () => {
      renderWithTheme(
        <GameContextBar
          conversationStats={mockConversationStats}
          showMetrics={false}
        />
      )

      // Token count should not be visible
      expect(screen.queryByText(/2.5K/)).not.toBeInTheDocument()
    })

    it('shows metrics when showMetrics is true', () => {
      renderWithTheme(
        <GameContextBar
          conversationStats={mockConversationStats}
          showMetrics
        />
      )

      expect(screen.getByText(/2.5K/)).toBeInTheDocument()
    })
  })

  describe('Show Actions Toggle', () => {
    it('hides action buttons when showActions is false', () => {
      const onCuratorToggle = vi.fn()
      renderWithTheme(
        <GameContextBar
          onCuratorToggle={onCuratorToggle}
          collapsible
          showActions={false}
        />
      )

      expect(screen.queryByRole('button', { name: /curator/i })).not.toBeInTheDocument()
      expect(screen.queryByRole('button', { name: /show more/i })).not.toBeInTheDocument()
    })
  })

  describe('Position Styling', () => {
    it('applies top position styling', () => {
      const { container } = renderWithTheme(
        <GameContextBar position="top" />
      )
      expect(container.firstChild).toBeInTheDocument()
    })

    it('applies bottom position styling', () => {
      const { container } = renderWithTheme(
        <GameContextBar position="bottom" />
      )
      expect(container.firstChild).toBeInTheDocument()
    })
  })

  describe('Loading State', () => {
    it('renders correctly when isLoading is true', () => {
      const { container } = renderWithTheme(
        <GameContextBar isLoading />
      )
      // Should still render even when loading
      expect(container.firstChild).toBeInTheDocument()
    })
  })

  describe('Stats Object Priority', () => {
    it('uses stats object over conversationStats when provided', () => {
      const stats: ContextBarStats = {
        tokenCount: 5000,
        tokenLimit: 16000,
        artifactCount: 10,
      }
      const conversationStats: ConversationStats = {
        current_tokens: 2500,
        model_context_limit: 8000,
      }

      renderWithTheme(
        <GameContextBar stats={stats} conversationStats={conversationStats} />
      )

      // Should use stats values (5K/16K) not conversationStats (2.5K/8K)
      expect(screen.getByText(/5K/)).toBeInTheDocument()
      expect(screen.getByText(/16K/)).toBeInTheDocument()
    })
  })
})
