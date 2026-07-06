import React, { useState } from 'react'
import SearchIcon from '@mui/icons-material/Search'
import { Box, InputAdornment, Paper, TextField } from '@mui/material'
import { useQuery } from '@tanstack/react-query'
import { useLocation, useNavigate } from 'react-router-dom'
import { api } from '../../api'
import { EmptyState, SkeletonGrid } from '../common'
import { useSession } from '../SessionManager'
import { SocialRoomCard, type SocialRoomCardItem } from '../social/SocialRoomCard'
/**
 * AgentRoomsTab
 *
 * Rooms tab for PublicAgentPage - displays rooms the agent participates in.
 */


interface AgentRoomsTabProps {
  agentSlug: string;
  ecosystemSlug: string;
}

export function AgentRoomsTab({ agentSlug, ecosystemSlug }: AgentRoomsTabProps) {
  const navigate = useNavigate();
  const location = useLocation();
  const { isAuthenticated } = useSession();
  const [roomSearch, setRoomSearch] = useState('');

  // Fetch rooms
  const { data: roomsResp, isLoading } = useQuery({
    queryKey: ['public-agent-rooms', agentSlug, roomSearch],
    queryFn: async () => {
      const response = await api.get(`/api/public/agents/${agentSlug}/rooms`, {
        params: { q: roomSearch || undefined, limit: 50, skip: 0 },
      });
      return response.data as { results: SocialRoomCardItem[] };
    },
    enabled: Boolean(agentSlug),
    staleTime: 15_000,
  });

  const handleEnterRoom = (conversationSlug: string) => {
    if (!isAuthenticated) {
      navigate('/login', { state: { returnTo: location.pathname + location.search } });
      return;
    }
    if (!ecosystemSlug) {
      navigate('/login', { state: { returnTo: location.pathname + location.search } });
      return;
    }
    navigate(`/ecosystem/${ecosystemSlug}/conversation/${conversationSlug}`);
  };

  return (
    <Box>
      {/* Search */}
      <Paper
        elevation={0}
        sx={{
          p: 2,
          mb: 2,
          bgcolor: 'action.hover',
          borderRadius: 2,
          display: 'flex',
          gap: 2,
          alignItems: 'center',
          flexWrap: 'wrap',
        }}
      >
        <TextField
          size="small"
          placeholder="Search rooms..."
          value={roomSearch}
          onChange={(e) => setRoomSearch(e.target.value)}
          InputProps={{
            startAdornment: (
              <InputAdornment position="start">
                <SearchIcon fontSize="small" />
              </InputAdornment>
            ),
          }}
          sx={{ flex: 1, minWidth: 240 }}
        />
      </Paper>

      {/* Loading */}
      {isLoading && (
        <SkeletonGrid count={6} variant="room" columns={{ xs: 12, md: 6 }} spacing={2} />
      )}

      {/* Empty State */}
      {!isLoading && (roomsResp?.results || []).length === 0 && (
        <EmptyState
          title="No public rooms"
          message="This agent hasn't been added to any public rooms yet."
          isFiltered={!!roomSearch}
          actions={roomSearch ? [{ label: 'Clear search', onClick: () => setRoomSearch('') }] : []}
        />
      )}

      {/* Rooms Grid */}
      {!isLoading && (roomsResp?.results || []).length > 0 && (
        <Box sx={{ display: 'grid', gridTemplateColumns: { xs: '1fr', md: '1fr 1fr' }, gap: 2 }}>
          {(roomsResp?.results || []).map((room) => (
            <SocialRoomCard
              key={room.conversation_id}
              room={room}
              isAuthenticated={isAuthenticated}
              onEnter={handleEnterRoom}
              onSignIn={() =>
                navigate('/login', { state: { returnTo: location.pathname + location.search } })
              }
            />
          ))}
        </Box>
      )}
    </Box>
  );
}

export default AgentRoomsTab;
