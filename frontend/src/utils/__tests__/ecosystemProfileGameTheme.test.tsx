import { describe, expect, it, vi } from 'vitest'
import { render, screen, fireEvent } from '@testing-library/react'
import React from 'react'
import { MemoryRouter } from 'react-router-dom'
import { buildGameTabsConfig } from '../ecosystemProfileTabs'
import { ActivityViewToggle } from '../../components/discovery/activity/components/ActivityViewToggle'
import { ActivityRefreshIndicator } from '../../components/discovery/activity/components/ActivityRefreshIndicator'
import { ActivitySummaryBand } from '../../components/discovery/activity/components/ActivitySummaryBand'
import { PublicErrorState } from '../../components/common/PublicErrorState'
import type { ActivityStats } from '../../components/discovery/activity/utils/activityStats'

describe('buildGameTabsConfig', () => {
  it('filters tabs by visible set and preserves order', () => {
    const tabs = buildGameTabsConfig(
      ['stream', 'agents', 'work'] as const,
      {
        stream: { label: 'Stream' },
        agents: { label: 'Agents' },
        work: { label: 'Work' },
      },
      new Set(['stream', 'work']),
    )

    expect(tabs.map((t) => t.value)).toEqual(['stream', 'work'])
    expect(tabs[0].label).toBe('Stream')
  })
})

describe('migrated activity chrome', () => {
  it('ActivityViewToggle switches modes via GameChip controls', () => {
    const onChange = vi.fn()
    render(<ActivityViewToggle viewMode="feed" onViewModeChange={onChange} />)

    fireEvent.click(screen.getByLabelText('Table view'))
    expect(onChange).toHaveBeenCalledWith('table')
  })

  it('ActivityRefreshIndicator renders refresh GameButton', () => {
    const onRefresh = vi.fn()
    render(
      <ActivityRefreshIndicator
        lastUpdated={new Date('2026-06-17T12:00:00Z')}
        isRefreshing={false}
        onRefresh={onRefresh}
      />,
    )

    fireEvent.click(screen.getByLabelText('Refresh activity'))
    expect(onRefresh).toHaveBeenCalledTimes(1)
  })

  it('ActivitySummaryBand renders GameMetricCard tiles', () => {
    const stats: ActivityStats = {
      todayCount: 3,
      totalCount: 42,
      topCategory: 'social',
      activeAgentCount: 2,
    }

    render(<ActivitySummaryBand stats={stats} />)

    expect(screen.getByText("Today's Activity")).toBeInTheDocument()
    expect(screen.getByText('3')).toBeInTheDocument()
    expect(screen.getByText('Active Agents')).toBeInTheDocument()
  })
})

describe('PublicErrorState GameAlert', () => {
  it('renders title and message in GameAlert shell', () => {
    render(
      <MemoryRouter>
        <PublicErrorState title="Test error" message="Something failed." />
      </MemoryRouter>,
    )

    expect(screen.getByText('Test error')).toBeInTheDocument()
    expect(screen.getByText('Something failed.')).toBeInTheDocument()
  })
})
