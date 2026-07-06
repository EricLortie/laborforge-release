import React, { useEffect, useMemo, useState } from 'react'
import BackIcon from '@mui/icons-material/ArrowBack'
import ExploreIcon from '@mui/icons-material/Explore'
import LogoutIcon from '@mui/icons-material/Logout'
import OpenIcon from '@mui/icons-material/OpenInNew'
import { Box, Container, Stack, Typography } from '@mui/material'
import { useNavigate } from 'react-router-dom'
import { api } from '../api'
import {
  GameAlert,
  GameButton,
  GameCard,
  GameChip,
  GamePaginationControls,
  GamePanel,
  GameResultsCount,
  GameSelect,
  GameTextField
} from '../components/game'
import { useSession } from '../components/SessionManager'

/**
 * MyEcosystemsPage
 *
 * Shows the authenticated user's joined ecosystems (or all ecosystems for superusers).
 * This is intentionally NOT ecosystem-scoped so users with zero memberships still have a valid landing page.
 */

type UserEcosystem = {
  id: number;
  slug: string;
  name: string;
  role?: string;
  description?: string | null;
  access_level?: string | null;
  listed?: boolean | null;
  is_platform?: boolean | null;
  is_active?: boolean;
  logo_url?: string | null;
  cover_photo_url?: string | null;
  updated_at?: string | null;
};

type EcosystemListResponse = {
  total: number
  skip: number
  limit: number
  results: UserEcosystem[]
}

export default function MyEcosystemsPage() {
  const navigate = useNavigate();
  const { user, logout } = useSession();

  const [ecosystems, setEcosystems] = useState<UserEcosystem[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [search, setSearch] = useState('');
  const [debouncedSearch, setDebouncedSearch] = useState('');
  const [roleFilter, setRoleFilter] = useState<'all' | 'admin' | 'member'>('all');
  // Superusers see all ecosystems (including inactive) by default
  const [includeInactive, setIncludeInactive] = useState(true);
  const [sort, setSort] = useState<'updated_desc' | 'name_asc' | 'id_asc'>('updated_desc')
  const [page, setPage] = useState(0)
  const [rowsPerPage, setRowsPerPage] = useState(20)
  const [total, setTotal] = useState(0)

  useEffect(() => {
    const t = window.setTimeout(() => {
      setDebouncedSearch(search.trim())
      setPage(0)
    }, 250)
    return () => window.clearTimeout(t)
  }, [search])

  useEffect(() => {
    const load = async () => {
      setLoading(true);
      setError(null);
      try {
        const params: Record<string, any> = {
          limit: rowsPerPage,
          skip: page * rowsPerPage,
        };
        if (debouncedSearch) params.q = debouncedSearch;
        if (user?.is_superuser) {
          if (includeInactive) params.include_inactive = true;
        } else if (roleFilter !== 'all') {
          params.role = roleFilter;
        }

        if (sort === 'updated_desc') {
          params.sort_by = 'updated_at'
          params.sort_dir = 'desc'
        } else if (sort === 'name_asc') {
          params.sort_by = 'name'
          params.sort_dir = 'asc'
        } else {
          params.sort_by = 'id'
          params.sort_dir = 'asc'
        }

        const resp = await api.get<EcosystemListResponse | UserEcosystem[]>('/api/ecosystems', { params });
        const payload: any = resp.data
        if (payload && Array.isArray(payload.results)) {
          setEcosystems(payload.results)
          setTotal(typeof payload.total === 'number' ? payload.total : payload.results.length)
        } else {
          const list = Array.isArray(payload) ? payload : []
          setEcosystems(list)
          setTotal(list.length)
        }
      } catch (e: any) {
        setError(e?.response?.data?.detail || 'Failed to load ecosystems');
      } finally {
        setLoading(false);
      }
    };
    void load();
  }, [debouncedSearch, roleFilter, includeInactive, user?.is_superuser, page, rowsPerPage, sort]);

  const hasAny = ecosystems.length > 0;
  const heading = useMemo(() => {
    if (user?.is_superuser) return 'Ecosystems';
    return 'My Ecosystems';
  }, [user?.is_superuser]);

  const totalPages = Math.ceil(total / rowsPerPage);

  // Build filter options
  const roleOptions = [
    { value: 'all', label: 'All roles' },
    { value: 'admin', label: 'Admin' },
    { value: 'member', label: 'Member' },
  ];

  const statusOptions = [
    { value: 'all', label: 'All ecosystems' },
    { value: 'active', label: 'Active only' },
  ];

  const sortOptions = [
    { value: 'updated_desc', label: 'Recently updated' },
    { value: 'name_asc', label: 'Name (A–Z)' },
    { value: 'id_asc', label: 'Oldest first' },
  ];

  return (
    <Box
      sx={{
        minHeight: '100vh',
        bgcolor: 'var(--game-bg-dark, #0a0a0f)',
        backgroundImage: `
          radial-gradient(ellipse at 30% 20%, rgba(0, 240, 255, 0.06) 0%, transparent 50%),
          radial-gradient(ellipse at 70% 80%, rgba(255, 0, 255, 0.04) 0%, transparent 50%)
        `,
      }}
    >
      <Container maxWidth="xl" sx={{ py: 4 }}>
        {/* Header Actions */}
        <Box sx={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', mb: 3 }}>
          <GameButton
            variant="ghost"
            startIcon={<BackIcon />}
            onClick={() => navigate(-1)}
          >
            Back
          </GameButton>
          <GameButton
            variant="secondary"
            startIcon={<LogoutIcon />}
            onClick={() => logout()}
          >
            Logout
          </GameButton>
        </Box>

        <GamePanel
          variant="elevated"
          title={heading}
          subtitle={user?.email || 'Signed in'}
          glowColor="var(--game-primary)"
        >
          {/* Filters */}
          <Box
            sx={{
              display: 'flex',
              gap: 1.5,
              flexWrap: 'wrap',
              alignItems: 'flex-end',
              mb: 3,
              p: 2,
              bgcolor: 'var(--game-surface-dark)',
              borderRadius: '12px',
              border: '1px solid var(--game-border-subtle)',
            }}
          >
            <Box sx={{ flex: '1 1 260px', minWidth: 200 }}>
              <GameTextField
                gameVariant="search"
                label="Search ecosystems"
                value={search}
                onChange={(e) => setSearch(e.target.value)}
                gameSize="md"
                fullWidth
              />
            </Box>

            {!user?.is_superuser ? (
              <Box sx={{ minWidth: 180 }}>
                <GameSelect
                  label="Role"
                  value={roleFilter}
                  options={roleOptions}
                  onChange={(val) => setRoleFilter(val as 'all' | 'admin' | 'member')}
                  gameSize="md"
                />
              </Box>
            ) : (
              <Box sx={{ minWidth: 200 }}>
                <GameSelect
                  label="Status"
                  value={includeInactive ? 'all' : 'active'}
                  options={statusOptions}
                  onChange={(val) => setIncludeInactive(val === 'all')}
                  gameSize="md"
                />
              </Box>
            )}

            <Box sx={{ minWidth: 200 }}>
              <GameSelect
                label="Sort"
                value={sort}
                options={sortOptions}
                onChange={(val) => {
                  setSort(val as 'updated_desc' | 'name_asc' | 'id_asc')
                  setPage(0)
                }}
                gameSize="md"
              />
            </Box>
          </Box>

          {/* Error */}
          {error && (
            <GameAlert severity="error" dismissible onClose={() => setError(null)} sx={{ mb: 2 }}>
              {error}
            </GameAlert>
          )}

          {/* Loading */}
          {loading ? (
            <Typography
              sx={{
                color: 'var(--game-text-secondary)',
                fontFamily: 'var(--game-font-body)',
                textAlign: 'center',
                py: 4,
              }}
            >
              Loading ecosystems...
            </Typography>
          ) : hasAny ? (
            <>
              <GameResultsCount
                shown={ecosystems.length}
                total={total}
                entityName="ecosystems"
                sx={{ mb: 2 }}
              />
              <Stack spacing={1.5}>
                {ecosystems.map((eco) => (
                  <GameCard
                    key={eco.id}
                    variant="default"
                    size="md"
                    interactive
                    glowIntensity="subtle"
                    onClick={() => navigate(`/ecosystem/${eco.slug}/dashboard`)}
                    sx={{ cursor: 'pointer' }}
                  >
                    <Box sx={{ display: 'flex', justifyContent: 'space-between', gap: 2, flexWrap: 'wrap' }}>
                      <Box sx={{ minWidth: 240, flex: '1 1 320px' }}>
                        <Typography
                          sx={{
                            fontFamily: 'var(--game-font-heading)',
                            fontWeight: 700,
                            fontSize: '1.1rem',
                            color: 'var(--game-text-primary)',
                            mb: 0.25,
                          }}
                        >
                          {eco.name}
                        </Typography>
                        <Typography
                          sx={{
                            fontFamily: 'var(--game-font-body)',
                            fontSize: '0.8rem',
                            color: 'var(--game-text-muted)',
                          }}
                        >
                          {eco.slug}
                          {eco.role ? ` • ${eco.role}` : ''}
                          {eco.access_level ? ` • ${eco.access_level}` : ''}
                        </Typography>
                        {eco.description ? (
                          <Typography
                            sx={{
                              fontFamily: 'var(--game-font-body)',
                              fontSize: '0.875rem',
                              color: 'var(--game-text-secondary)',
                              mt: 1,
                              lineHeight: 1.5,
                            }}
                          >
                            {eco.description}
                          </Typography>
                        ) : (
                          <Typography
                            sx={{
                              fontFamily: 'var(--game-font-body)',
                              fontSize: '0.875rem',
                              color: 'var(--game-text-muted)',
                              mt: 1,
                              fontStyle: 'italic',
                            }}
                          >
                            No description yet.
                          </Typography>
                        )}
                      </Box>

                      <Box sx={{ display: 'flex', flexDirection: 'column', alignItems: 'flex-end', gap: 1 }}>
                        <Box sx={{ display: 'flex', gap: 0.5, flexWrap: 'wrap', justifyContent: 'flex-end' }}>
                          {eco.is_active === false && (
                            <GameChip
                              size="small"
                              label="INACTIVE"
                              sx={{
                                fontWeight: 700,
                                fontFamily: 'var(--game-font-heading)',
                                bgcolor: 'var(--game-danger-glow)',
                                color: 'var(--game-danger)',
                                border: '1px solid var(--game-danger)',
                                fontSize: '0.65rem',
                              }}
                            />
                          )}
                          {eco.is_platform && (
                            <GameChip
                              size="small"
                              label="Platform"
                              variant="outlined"
                              sx={{
                                fontFamily: 'var(--game-font-heading)',
                                borderColor: 'var(--game-primary)',
                                color: 'var(--game-primary)',
                                fontSize: '0.65rem',
                              }}
                            />
                          )}
                          {eco.listed === true && (
                            <GameChip
                              size="small"
                              label="Listed"
                              variant="outlined"
                              sx={{
                                fontFamily: 'var(--game-font-heading)',
                                borderColor: 'var(--game-success)',
                                color: 'var(--game-success)',
                                fontSize: '0.65rem',
                              }}
                            />
                          )}
                        </Box>
                        <GameButton
                          variant="primary"
                          size="md"
                          endIcon={<OpenIcon />}
                          onClick={(e) => {
                            e.stopPropagation();
                            navigate(`/ecosystem/${eco.slug}/dashboard`);
                          }}
                        >
                          Open
                        </GameButton>
                      </Box>
                    </Box>
                  </GameCard>
                ))}
              </Stack>

              {/* Pagination */}
              {totalPages > 1 && (
                <Box sx={{ mt: 3 }}>
                  <GamePaginationControls
                    page={page}
                    totalPages={totalPages}
                    onPageChange={setPage}
                    size="sm"
                    styledPageInfo
                    agentId="my-ecosystems-pagination"
                  />
                </Box>
              )}
            </>
          ) : (
            <Box sx={{ textAlign: 'center', py: 4 }}>
              <GameAlert severity="info" sx={{ mb: 3 }}>
                This account is signed in, but it doesn't belong to any ecosystems yet.
              </GameAlert>
              <Stack spacing={1.5} alignItems="center">
                <GameButton
                  variant="primary"
                  size="lg"
                  startIcon={<ExploreIcon />}
                  onClick={() => navigate('/discover')}
                  glow
                  glowColor="var(--game-primary)"
                >
                  Browse Discover
                </GameButton>
                <Typography
                  sx={{
                    color: 'var(--game-text-muted)',
                    fontFamily: 'var(--game-font-body)',
                    fontSize: '0.8rem',
                  }}
                >
                  To join an ecosystem, you'll typically need an invite link from an ecosystem admin.
                </Typography>
              </Stack>
            </Box>
          )}
        </GamePanel>
      </Container>
    </Box>
  );
}
