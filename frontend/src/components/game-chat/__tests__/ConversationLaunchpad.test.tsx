import { ThemeProvider, createTheme } from '@mui/material/styles'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import { ConversationLaunchpad } from '../ConversationLaunchpad'

vi.mock('../../../api', () => ({ getAgentModalities: vi.fn() }))
import { getAgentModalities } from '../../../api'

const mockGet = getAgentModalities as unknown as ReturnType<typeof vi.fn>

const theme = createTheme({ palette: { mode: 'dark' } })

function renderLaunchpad(props: Partial<React.ComponentProps<typeof ConversationLaunchpad>> = {}) {
  const onSelect = props.onSelect || vi.fn()
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const utils = render(
    <QueryClientProvider client={client}>
      <ThemeProvider theme={theme}>
        <ConversationLaunchpad
          agentId={1}
          onSelect={onSelect}
          fallback={<div data-testid="fallback">composer</div>}
          {...props}
        />
      </ThemeProvider>
    </QueryClientProvider>
  )
  return { onSelect, ...utils }
}

function modalitiesResponse(start_experience: string, modalities: any[]) {
  return { data: { agent_id: 1, start_experience, modalities } }
}

const TILE = (key: string, enabled = true, extra: any = {}) => ({
  key,
  label: key,
  icon: 'message',
  description: '',
  enabled,
  surface_verified: true,
  ...extra,
})

describe('ConversationLaunchpad', () => {
  it('renders enabled tiles for a launchpad agent and hides disabled ones', async () => {
    mockGet.mockResolvedValue(modalitiesResponse('launchpad', [
      TILE('chat'),
      TILE('generate_image'),
      TILE('code', false, { reason: 'no_tool' }),
    ]))
    renderLaunchpad()
    await waitFor(() => expect(screen.getByTestId('launchpad-tile-generate_image')).toBeInTheDocument())
    expect(screen.getByTestId('launchpad-tile-chat')).toBeInTheDocument()
    expect(screen.queryByTestId('launchpad-tile-code')).not.toBeInTheDocument()
  })

  it('calls onSelect with the picked modality and dismisses to the fallback', async () => {
    mockGet.mockResolvedValue(modalitiesResponse('launchpad', [TILE('generate_image')]))
    const { onSelect } = renderLaunchpad()
    await waitFor(() => expect(screen.getByTestId('launchpad-tile-generate_image')).toBeInTheDocument())
    fireEvent.click(screen.getByTestId('launchpad-tile-generate_image'))
    expect(onSelect).toHaveBeenCalledWith(expect.objectContaining({ key: 'generate_image' }))
    await waitFor(() => expect(screen.getByTestId('fallback')).toBeInTheDocument())
  })

  it('renders the fallback (not the launchpad) for a text-mode agent', async () => {
    mockGet.mockResolvedValue(modalitiesResponse('text', [TILE('chat')]))
    renderLaunchpad()
    await waitFor(() => expect(screen.getByTestId('fallback')).toBeInTheDocument())
    expect(screen.queryByTestId('conversation-launchpad')).not.toBeInTheDocument()
  })

  it('shows the launchpad for a text-mode agent when forced', async () => {
    mockGet.mockResolvedValue(modalitiesResponse('text', [TILE('chat')]))
    renderLaunchpad({ force: true })
    await waitFor(() => expect(screen.getByTestId('conversation-launchpad')).toBeInTheDocument())
  })

  it('dismisses to the fallback via "just type instead"', async () => {
    mockGet.mockResolvedValue(modalitiesResponse('launchpad', [TILE('generate_image')]))
    renderLaunchpad()
    await waitFor(() => expect(screen.getByTestId('launchpad-dismiss')).toBeInTheDocument())
    fireEvent.click(screen.getByTestId('launchpad-dismiss'))
    await waitFor(() => expect(screen.getByTestId('fallback')).toBeInTheDocument())
  })
})
