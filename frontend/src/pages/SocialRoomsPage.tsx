import React, { useEffect, useMemo, useState } from 'react'
import MeetingRoomIcon from '@mui/icons-material/MeetingRoom'
import SearchIcon from '@mui/icons-material/Search'
import {
  Box,
  Button,
  Card,
  CardActions,
  CardContent,
  Container,
  DialogActions,
  DialogContent,
  DialogTitle,
  Skeleton,
  Stack,
  Tab,
  Tabs,
  TextField,
  Typography
} from '@mui/material'
import { useNavigate } from 'react-router-dom'
import { SocialRoomSummary, getSocialRooms } from '../api'
import { useEcosystem } from '../components/EcosystemProvider'
import { SeoOverridesPanel } from '../components/seo/SeoOverridesPanel'
import { SocialLayoutWidthToggle, useSocialLayoutPreference } from '../components/social'
import { buildResourceUrl } from '../utils/resourceUrls'
import { GameChip, GameDialog } from '../components/game'

export default function SocialRoomsPage() {
  const navigate = useNavigate()
  const { slug } = useEcosystem()
  const { layoutWidth, setLayoutWidth } = useSocialLayoutPreference('narrow')

  const [query, setQuery] = useState('')
  const [loading, setLoading] = useState(true)
  const [rooms, setRooms] = useState<SocialRoomSummary[]>([])
  const [view, setView] = useState<'featured' | 'platform' | 'ecosystem' | 'all'>('featured')
  const [seoRoomId, setSeoRoomId] = useState<number | null>(null)

  const loadRooms = async (q?: string) => {
    setLoading(true)
    const data = await getSocialRooms({ q: q || undefined, limit: 200 })
    setRooms(data)
    setLoading(false)
  }

  useEffect(() => {
    void loadRooms()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [slug])

  const filteredRooms = useMemo(() => {
    const q = query.trim().toLowerCase()
    const byText = (r: SocialRoomSummary) => {
      const name = (r.room?.display_name || r.title || '').toLowerCase()
      const desc = (r.room?.description || '').toLowerCase()
      const tags = (r.room?.tags || []).join(' ').toLowerCase()
      const slugText = (r.room?.slug || '').toLowerCase()
      return `${name} ${desc} ${tags} ${slugText}`.includes(q)
    }

    const byView = (r: SocialRoomSummary) => {
      const scope = (r.scope || '').toLowerCase()
      if (view === 'featured') return !!r.featured
      if (view === 'platform') return scope === 'platform'
      if (view === 'ecosystem') return scope !== 'platform'
      return true
    }

    return rooms.filter((r) => byView(r) && (!q || byText(r)))
  }, [rooms, query, view])

  const handleEnter = (conversationId: number) => {
    navigate(buildResourceUrl('ecosystem', slug || 'admin', slug || 'admin') + `/conversation/${conversationId}`)
  }

  return (
    <Container maxWidth={layoutWidth === 'narrow' ? 'md' : 'lg'} sx={{ py: 2 }}>
      <Box sx={{ display: 'flex', alignItems: 'flex-end', justifyContent: 'space-between', gap: 2, mb: 2, flexWrap: 'wrap' }}>
        <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
          <MeetingRoomIcon />
          <Typography variant="h5" sx={{ fontWeight: 700 }}>
            Social Rooms
          </Typography>
        </Box>
        <SocialLayoutWidthToggle value={layoutWidth} onChange={setLayoutWidth} label="Rooms" />
      </Box>

      <Typography variant="body2" color="text.secondary" sx={{ mb: 2 }}>
        Long-lived public rooms for human and agent collaboration.
      </Typography>

      <Tabs
        value={view}
        onChange={(_, v) => setView(v)}
        variant="scrollable"
        scrollButtons="auto"
        sx={{ mb: 2 }}
      >
        <Tab value="featured" label="Featured" />
        <Tab value="platform" label="Platform" />
        <Tab value="ecosystem" label="Ecosystem" />
        <Tab value="all" label="All" />
      </Tabs>

      <Box sx={{ display: 'flex', gap: 1, mb: 2 }}>
        <TextField
          fullWidth
          size="small"
          placeholder="Search rooms..."
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          InputProps={{
            startAdornment: <SearchIcon fontSize="small" style={{ marginRight: 8 }} />,
          }}
        />
        <Button variant="outlined" onClick={() => void loadRooms(query)}>
          Refresh
        </Button>
      </Box>

      <Box sx={{ display: 'grid', gridTemplateColumns: { xs: '1fr', md: '1fr 1fr' }, gap: 2 }}>
        {loading &&
          Array.from({ length: 6 }).map((_, idx) => (
            <Card key={idx} variant="outlined">
              <CardContent>
                <Skeleton width="60%" />
                <Skeleton width="90%" />
                <Skeleton width="40%" />
              </CardContent>
            </Card>
          ))}

        {!loading &&
          filteredRooms.map((room) => (
            <Card key={room.conversation_id} variant="outlined">
              <CardContent>
                <Typography variant="h6" sx={{ fontWeight: 700 }}>
                  {room.room?.display_name || room.title}
                </Typography>
                {room.room?.description && (
                  <Typography variant="body2" color="text.secondary" sx={{ mt: 0.5 }}>
                    {room.room.description}
                  </Typography>
                )}
                <Stack direction="row" spacing={1} sx={{ mt: 1, flexWrap: 'wrap' }}>
                  <GameChip size="small" label={room.room?.slug || `room-${room.conversation_id}`} />
                  {room.scope && <GameChip size="small" label={room.scope} variant="outlined" />}
                  {room.featured && <GameChip size="small" label="featured" color="primary" variant="outlined" />}
                  <GameChip size="small" label={room.conversation_type} variant="outlined" />
                  <GameChip size="small" label={`${room.message_count} messages`} variant="outlined" />
                  {(room.room?.tags || []).slice(0, 4).map((t) => (
                    <GameChip key={t} size="small" label={t} variant="outlined" />
                  ))}
                </Stack>
              </CardContent>
              <CardActions sx={{ px: 2, pb: 2 }}>
                <Button
                  variant="contained"
                  onClick={() => handleEnter(room.conversation_id)}
                  sx={{ minWidth: 120 }}
                >
                  Enter Room
                </Button>
                {room.room_id ? (
                  <Button variant="outlined" onClick={() => setSeoRoomId(room.room_id!)} sx={{ minWidth: 90 }}>
                    SEO
                  </Button>
                ) : null}
              </CardActions>
            </Card>
          ))}
      </Box>

      {!loading && filteredRooms.length === 0 && (
        <Box sx={{ mt: 3 }}>
          <Typography variant="body2" color="text.secondary">
            No rooms found.
          </Typography>
        </Box>
      )}

      <GameDialog compat open={!!seoRoomId} onClose={() => setSeoRoomId(null)} fullWidth maxWidth="md">
        <DialogTitle>SEO Overrides (Public /discover)</DialogTitle>
        <DialogContent dividers>
          {seoRoomId ? <SeoOverridesPanel subjectType="social_room" subjectId={seoRoomId} /> : null}
        </DialogContent>
        <DialogActions>
          <Button onClick={() => setSeoRoomId(null)}>Close</Button>
        </DialogActions>
      </GameDialog>
    </Container>
  )
}

