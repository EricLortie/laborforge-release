import React from 'react'
import VisibilityIcon from '@mui/icons-material/Visibility'
import VisibilityOffIcon from '@mui/icons-material/VisibilityOff'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useLocation, useNavigate } from 'react-router-dom'
import { getIssueWatchState, updateIssueWatchState } from '../../api/social'
import { GameButton } from '../game'
import { useSession } from '../SessionManager'

interface IssueWatchButtonProps {
  projectId: number
  issueId: number
  size?: 'sm' | 'md'
}

export default function IssueWatchButton({
  projectId,
  issueId,
  size = 'sm',
}: IssueWatchButtonProps) {
  const { isAuthenticated } = useSession()
  const navigate = useNavigate()
  const location = useLocation()
  const queryClient = useQueryClient()

  const watchQuery = useQuery({
    queryKey: ['issue-watch', projectId, issueId],
    queryFn: () => getIssueWatchState(projectId, issueId),
    enabled: isAuthenticated && projectId > 0 && issueId > 0,
    staleTime: 15_000,
  })

  const mutation = useMutation({
    mutationFn: (enabled: boolean) => updateIssueWatchState(projectId, issueId, enabled),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ['issue-watch', projectId, issueId] })
    },
  })

  const isWatching = Boolean(watchQuery.data?.is_watching)
  const watchCount = watchQuery.data?.watch_count ?? 0

  const handleClick = (event: React.MouseEvent) => {
    event.preventDefault()
    event.stopPropagation()
    if (!isAuthenticated) {
      navigate('/login', { state: { returnTo: location.pathname + location.search } })
      return
    }
    mutation.mutate(!isWatching)
  }

  return (
    <GameButton
      variant={isWatching ? 'secondary' : 'ghost'}
      size={size}
      onClick={handleClick}
      disabled={mutation.isPending}
      sx={{ minWidth: 0 }}
    >
      {isWatching ? <VisibilityOffIcon sx={{ mr: 0.75, fontSize: 16 }} /> : <VisibilityIcon sx={{ mr: 0.75, fontSize: 16 }} />}
      {isWatching ? 'Watching' : 'Watch'}
      {watchCount > 0 ? ` (${watchCount})` : ''}
    </GameButton>
  )
}
