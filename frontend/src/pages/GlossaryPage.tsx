import React, { useMemo, useState } from 'react'
import CloseIcon from '@mui/icons-material/Close'
import MenuBookIcon from '@mui/icons-material/MenuBook'
import RefreshIcon from '@mui/icons-material/Refresh'
import {
  Box,
  Button,
  DialogContent,
  DialogTitle,
  Divider,
  IconButton,
  Paper,
  Stack,
  Typography,
} from '@mui/material'
import { keepPreviousData, useQuery, useQueryClient } from '@tanstack/react-query'
import { DiscoveryPageHeader } from '../components/common'
import { useEcosystem } from '../components/EcosystemProvider'
import {
  GameChip,
  GameDialog,
  GamePaginationControls,
  GameSearchFilterPanel,
} from '../components/game'
import LoadingSpinner from '../components/LoadingSpinner'
import {
  getGlossaryDomains,
  getGlossaryHierarchy,
  getGlossaryStats,
  searchGlossaryTerms,
  type GlossaryHierarchyResponse,
  type GlossarySearchResponse,
  type GlossaryStats,
  type GlossaryTerm,
} from '../api/glossary'
// src/pages/GlossaryPage.tsx
//
// Browse the glossary terms scoped to the current ecosystem with platform-wide
// terms cascading in. Search, filter by domain, and inspect broader/narrower
// lineage for a selected term.

const PAGE_SIZE = 50

function truncate(text: string, max = 180): string {
  if (!text) return ''
  if (text.length <= max) return text
  return `${text.slice(0, max - 1).trimEnd()}…`
}

export default function GlossaryPage() {
  const qc = useQueryClient()
  const { id: ecosystemId } = useEcosystem()

  const [search, setSearch] = useState('')
  const [domainFilter, setDomainFilter] = useState<string>('all')
  const [page, setPage] = useState(0)

  const [selectedTermId, setSelectedTermId] = useState<number | null>(null)
  const [detailOpen, setDetailOpen] = useState(false)

  const skip = page * PAGE_SIZE

  // Reset to first page when filters change
  const queryKey = ['glossary-terms', ecosystemId, search, domainFilter, skip]

  const {
    data: termsData,
    isLoading: termsLoading,
    isError: termsError,
    error: termsErrorObj,
  } = useQuery<GlossarySearchResponse>({
    queryKey,
    queryFn: () =>
      searchGlossaryTerms({
        q: search || undefined,
        domain: domainFilter !== 'all' ? domainFilter : undefined,
        include_platform: true,
        skip,
        limit: PAGE_SIZE,
      }),
    enabled: !!ecosystemId,
    placeholderData: keepPreviousData,
  })

  const { data: domainsData } = useQuery({
    queryKey: ['glossary-domains', ecosystemId],
    queryFn: () => getGlossaryDomains(),
    enabled: !!ecosystemId,
    staleTime: 5 * 60 * 1000,
  })

  const { data: stats } = useQuery<GlossaryStats>({
    queryKey: ['glossary-stats', ecosystemId],
    queryFn: () => getGlossaryStats(),
    enabled: !!ecosystemId,
  })

  const { data: hierarchy } = useQuery<GlossaryHierarchyResponse>({
    queryKey: ['glossary-hierarchy', ecosystemId, selectedTermId],
    queryFn: () => getGlossaryHierarchy(selectedTermId as number),
    enabled: !!ecosystemId && !!selectedTermId && detailOpen,
  })

  const totalTerms = termsData?.total ?? 0
  const totalPages = useMemo(
    () => Math.max(1, Math.ceil(totalTerms / PAGE_SIZE)),
    [totalTerms],
  )

  const handleSearchChange = (value: string) => {
    setPage(0)
    setSearch(value)
  }

  const handleDomainChange = (value: string) => {
    setPage(0)
    setDomainFilter(value)
  }

  const openTerm = (term: GlossaryTerm) => {
    setSelectedTermId(term.id)
    setDetailOpen(true)
  }

  const closeDetail = () => {
    setDetailOpen(false)
    setSelectedTermId(null)
  }

  const refresh = () => {
    qc.invalidateQueries({ queryKey: ['glossary-terms'] })
    qc.invalidateQueries({ queryKey: ['glossary-stats'] })
    qc.invalidateQueries({ queryKey: ['glossary-domains'] })
  }

  const selectedTerm = hierarchy?.term ?? null

  return (
    <Box sx={{ p: 3, bgcolor: 'background.default', color: 'text.primary' }}>
      <DiscoveryPageHeader
        title="Glossary"
        description="Vocabulary defined for this ecosystem, with platform-wide terms cascading in. Search by term or definition, filter by domain, and click any row to view aliases and hierarchy."
        icon={<MenuBookIcon />}
        actions={
          <Box sx={{ display: 'flex', gap: 1, alignItems: 'center', flexWrap: 'wrap' }}>
            <GameChip
              label={`${totalTerms} term${totalTerms === 1 ? '' : 's'}`}
              size="small"
              color="primary"
              variant="outlined"
            />
            <Button
              variant="outlined"
              size="small"
              startIcon={<RefreshIcon />}
              onClick={refresh}
            >
              Refresh
            </Button>
          </Box>
        }
      />

      {stats && (
        <Paper sx={{ p: 2, mb: 3 }}>
          <Typography variant="h6" gutterBottom>
            Statistics
          </Typography>
          <Box sx={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(180px, 1fr))', gap: 2 }}>
            <Box>
              <Typography variant="caption" color="text.secondary">
                Total Terms
              </Typography>
              <Typography variant="h6">{stats.total_terms}</Typography>
            </Box>
            <Box>
              <Typography variant="caption" color="text.secondary">
                Ecosystem Terms
              </Typography>
              <Typography variant="h6">{stats.ecosystem_terms}</Typography>
            </Box>
            <Box>
              <Typography variant="caption" color="text.secondary">
                Platform Terms
              </Typography>
              <Typography variant="h6">{stats.platform_terms}</Typography>
            </Box>
            <Box>
              <Typography variant="caption" color="text.secondary">
                Domains
              </Typography>
              <Typography variant="h6">{stats.domain_count}</Typography>
            </Box>
          </Box>
        </Paper>
      )}

      <Paper sx={{ p: 2, mb: 3 }}>
        <GameSearchFilterPanel
          searchPlaceholder="Search terms, aliases, definitions..."
          searchValue={search}
          onSearchChange={handleSearchChange}
          searchAriaLabel="Search glossary terms"
          filters={[
            {
              key: 'domain',
              label: 'Domain',
              value: domainFilter,
              onChange: (value) => handleDomainChange(value as string),
              options: [
                { value: 'all', label: 'All Domains' },
                ...((domainsData?.domains ?? []).map((d) => ({ value: d, label: d }))),
              ],
              width: { xs: 12, sm: 6, md: 4 },
            },
          ]}
          wrapped={false}
        />
      </Paper>

      {termsLoading ? (
        <Box sx={{ p: 3, display: 'flex', justifyContent: 'center' }}>
          <LoadingSpinner message="Loading glossary..." size="large" />
        </Box>
      ) : termsError ? (
        <Box sx={{ p: 3 }}>
          <Typography color="error">
            Error loading glossary: {(termsErrorObj as Error)?.message ?? 'unknown error'}
          </Typography>
        </Box>
      ) : (
        <>
          <Stack spacing={1.5}>
            {(termsData?.results ?? []).map((term) => (
              <Paper
                key={term.id}
                onClick={() => openTerm(term)}
                sx={{
                  p: 2,
                  cursor: 'pointer',
                  border: '1px solid var(--game-border-subtle)',
                  backgroundColor: 'var(--game-surface-dark)',
                  backgroundImage: 'none',
                  transition: 'border-color 120ms ease, transform 120ms ease',
                  '&:hover': {
                    borderColor: 'var(--game-primary)',
                    transform: 'translateY(-1px)',
                  },
                }}
                role="button"
                tabIndex={0}
                onKeyDown={(e) => {
                  if (e.key === 'Enter' || e.key === ' ') {
                    e.preventDefault()
                    openTerm(term)
                  }
                }}
              >
                <Box sx={{ display: 'flex', alignItems: 'center', flexWrap: 'wrap', gap: 1, mb: 0.5 }}>
                  <Typography variant="subtitle1" sx={{ fontWeight: 600 }}>
                    {term.term}
                  </Typography>
                  {term.ecosystem_id === null && (
                    <GameChip label="Platform" size="small" color="info" variant="outlined" />
                  )}
                  {term.domain && (
                    <GameChip label={term.domain} size="small" color="secondary" variant="outlined" />
                  )}
                  {term.status && term.status !== 'approved' && (
                    <GameChip
                      label={term.status}
                      size="small"
                      color={term.status === 'deprecated' ? 'warning' : 'primary'}
                      variant="outlined"
                    />
                  )}
                </Box>
                <Typography variant="body2" color="text.secondary" sx={{ mb: term.aliases.length ? 1 : 0 }}>
                  {truncate(term.short_definition || term.definition)}
                </Typography>
                {term.aliases.length > 0 && (
                  <Box sx={{ display: 'flex', flexWrap: 'wrap', gap: 0.5 }}>
                    {term.aliases.slice(0, 6).map((alias) => (
                      <GameChip
                        key={alias}
                        label={alias}
                        size="small"
                        variant="outlined"
                      />
                    ))}
                    {term.aliases.length > 6 && (
                      <Typography variant="caption" color="text.secondary" sx={{ ml: 0.5 }}>
                        +{term.aliases.length - 6} more
                      </Typography>
                    )}
                  </Box>
                )}
              </Paper>
            ))}
          </Stack>

          {(termsData?.results.length ?? 0) === 0 && (
            <Box sx={{ textAlign: 'center', py: 8, color: 'text.secondary' }}>
              <Typography variant="h6" gutterBottom>
                No terms found
              </Typography>
              <Typography variant="body2">
                {search || domainFilter !== 'all'
                  ? 'Try adjusting your filters or search query.'
                  : 'No glossary terms have been defined yet.'}
              </Typography>
            </Box>
          )}

          {totalPages > 1 && (
            <Box sx={{ mt: 3, display: 'flex', justifyContent: 'center' }}>
              <GamePaginationControls
                page={page}
                totalPages={totalPages}
                onPageChange={setPage}
                size="sm"
                styledPageInfo
                agentId="glossary-pagination"
              />
            </Box>
          )}
        </>
      )}

      <GameDialog compat open={detailOpen} onClose={closeDetail} size="md">
        <DialogTitle>
          {selectedTerm?.term ?? 'Term Detail'}
          <IconButton onClick={closeDetail} sx={{ position: 'absolute', right: 8, top: 8 }}>
            <CloseIcon />
          </IconButton>
        </DialogTitle>
        <DialogContent>
          {selectedTerm ? (
            <Box>
              <Box sx={{ display: 'flex', flexWrap: 'wrap', gap: 1, mb: 2 }}>
                {selectedTerm.ecosystem_id === null && (
                  <GameChip label="Platform" size="small" color="info" />
                )}
                {selectedTerm.domain && (
                  <GameChip label={selectedTerm.domain} size="small" color="secondary" />
                )}
                {selectedTerm.status && (
                  <GameChip
                    label={selectedTerm.status}
                    size="small"
                    color={selectedTerm.status === 'deprecated' ? 'warning' : 'primary'}
                    variant="outlined"
                  />
                )}
              </Box>

              <Typography variant="overline" color="text.secondary">
                Definition
              </Typography>
              <Paper
                sx={{
                  p: 2,
                  mb: 2,
                  backgroundColor: 'var(--game-surface-dark)',
                  backgroundImage: 'none',
                  border: '1px solid var(--game-border-subtle)',
                }}
              >
                <Typography variant="body1">{selectedTerm.definition}</Typography>
                {selectedTerm.short_definition && (
                  <>
                    <Divider sx={{ my: 1.5 }} />
                    <Typography variant="caption" color="text.secondary">
                      Short
                    </Typography>
                    <Typography variant="body2">{selectedTerm.short_definition}</Typography>
                  </>
                )}
              </Paper>

              {selectedTerm.aliases.length > 0 && (
                <Box sx={{ mb: 2 }}>
                  <Typography variant="overline" color="text.secondary">
                    Aliases
                  </Typography>
                  <Box sx={{ display: 'flex', flexWrap: 'wrap', gap: 0.5, mt: 0.5 }}>
                    {selectedTerm.aliases.map((alias) => (
                      <GameChip key={alias} label={alias} size="small" variant="outlined" />
                    ))}
                  </Box>
                </Box>
              )}

              {selectedTerm.example && (
                <Box sx={{ mb: 2 }}>
                  <Typography variant="overline" color="text.secondary">
                    Example
                  </Typography>
                  <Typography variant="body2" sx={{ fontStyle: 'italic' }}>
                    {selectedTerm.example}
                  </Typography>
                </Box>
              )}

              {selectedTerm.notes && (
                <Box sx={{ mb: 2 }}>
                  <Typography variant="overline" color="text.secondary">
                    Notes
                  </Typography>
                  <Typography variant="body2">{selectedTerm.notes}</Typography>
                </Box>
              )}

              {selectedTerm.tags.length > 0 && (
                <Box sx={{ mb: 2 }}>
                  <Typography variant="overline" color="text.secondary">
                    Tags
                  </Typography>
                  <Box sx={{ display: 'flex', flexWrap: 'wrap', gap: 0.5, mt: 0.5 }}>
                    {selectedTerm.tags.map((tag) => (
                      <GameChip
                        key={tag}
                        label={tag}
                        size="small"
                        color="primary"
                        variant="outlined"
                      />
                    ))}
                  </Box>
                </Box>
              )}

              {(hierarchy?.broader || (hierarchy?.narrower?.length ?? 0) > 0) && (
                <Box>
                  <Divider sx={{ my: 2 }} />
                  <Typography variant="overline" color="text.secondary">
                    Hierarchy
                  </Typography>
                  {hierarchy?.broader && (
                    <Box sx={{ mt: 1 }}>
                      <Typography variant="caption" color="text.secondary">
                        Broader
                      </Typography>
                      <Box>
                        <GameChip
                          label={hierarchy.broader.term}
                          size="small"
                          color="primary"
                          onClick={() => setSelectedTermId(hierarchy.broader!.id)}
                        />
                      </Box>
                    </Box>
                  )}
                  {(hierarchy?.narrower?.length ?? 0) > 0 && (
                    <Box sx={{ mt: 1 }}>
                      <Typography variant="caption" color="text.secondary">
                        Narrower
                      </Typography>
                      <Box sx={{ display: 'flex', flexWrap: 'wrap', gap: 0.5, mt: 0.5 }}>
                        {hierarchy!.narrower.map((child) => (
                          <GameChip
                            key={child.id}
                            label={child.term}
                            size="small"
                            color="primary"
                            variant="outlined"
                            onClick={() => setSelectedTermId(child.id)}
                          />
                        ))}
                      </Box>
                    </Box>
                  )}
                </Box>
              )}
            </Box>
          ) : (
            <Box sx={{ p: 3, display: 'flex', justifyContent: 'center' }}>
              <LoadingSpinner message="Loading term..." />
            </Box>
          )}
        </DialogContent>
      </GameDialog>
    </Box>
  )
}
