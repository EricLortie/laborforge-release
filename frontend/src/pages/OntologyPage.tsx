import React, { useMemo, useState } from 'react'
import AccountTreeIcon from '@mui/icons-material/AccountTree'
import ArrowIncomingIcon from '@mui/icons-material/ArrowDownward'
import ArrowOutgoingIcon from '@mui/icons-material/ArrowUpward'
import CloseIcon from '@mui/icons-material/Close'
import RefreshIcon from '@mui/icons-material/Refresh'
import {
  Box,
  Button,
  DialogContent,
  DialogTitle,
  Divider,
  Drawer,
  IconButton,
  Paper,
  Stack,
  Typography,
} from '@mui/material'
import {
  keepPreviousData,
  useQuery,
  useQueryClient,
} from '@tanstack/react-query'
import { DiscoveryPageHeader } from '../components/common'
import { useEcosystem } from '../components/EcosystemProvider'
import {
  GameChip,
  GamePaginationControls,
  GameSearchFilterPanel,
  GameTabs,
  type GameTab,
} from '../components/game'
import LoadingSpinner from '../components/LoadingSpinner'
import {
  getOntologyEntityRelationships,
  getOntologyEntityTypes,
  getOntologyRelationshipTypes,
  getOntologyStats,
  searchOntologyEntities,
  type OntologyEntity,
  type OntologyEntitySearchResponse,
  type OntologyEntityType,
  type OntologyEntityTypesResponse,
  type OntologyRelationship,
  type OntologyRelationshipListResponse,
  type OntologyRelationshipType,
  type OntologyRelationshipTypesResponse,
  type OntologyStats,
} from '../api/ontology'
// src/pages/OntologyPage.tsx
//
// Browse the ontology for the current ecosystem: entity types, relationship
// types, and the entities themselves. Selecting an entity opens a side panel
// listing its outgoing and incoming relationships.

const PAGE_SIZE = 50

type TabValue = 'entity-types' | 'relationship-types' | 'entities'

const TABS: GameTab[] = [
  { value: 'entity-types', label: 'Entity Types' },
  { value: 'relationship-types', label: 'Relationships' },
  { value: 'entities', label: 'Entities' },
]

export default function OntologyPage() {
  const qc = useQueryClient()
  const { id: ecosystemId } = useEcosystem()

  const [tab, setTab] = useState<TabValue>('entity-types')

  // Entities tab state
  const [entitySearch, setEntitySearch] = useState('')
  const [entityTypeFilter, setEntityTypeFilter] = useState<string>('all')
  const [entityPage, setEntityPage] = useState(0)

  // Entity detail side panel state
  const [selectedEntityId, setSelectedEntityId] = useState<number | null>(null)

  const { data: stats } = useQuery<OntologyStats>({
    queryKey: ['ontology-stats', ecosystemId],
    queryFn: () => getOntologyStats(),
    enabled: !!ecosystemId,
  })

  const { data: entityTypesData } = useQuery<OntologyEntityTypesResponse>({
    queryKey: ['ontology-entity-types', ecosystemId],
    queryFn: () => getOntologyEntityTypes(),
    enabled: !!ecosystemId,
    staleTime: 5 * 60 * 1000,
  })

  const { data: relationshipTypesData } = useQuery<OntologyRelationshipTypesResponse>({
    queryKey: ['ontology-relationship-types', ecosystemId],
    queryFn: () => getOntologyRelationshipTypes(),
    enabled: !!ecosystemId,
    staleTime: 5 * 60 * 1000,
  })

  const entitiesQueryKey = [
    'ontology-entities',
    ecosystemId,
    entitySearch,
    entityTypeFilter,
    entityPage,
  ]

  const {
    data: entitiesData,
    isLoading: entitiesLoading,
    isError: entitiesError,
    error: entitiesErrorObj,
  } = useQuery<OntologyEntitySearchResponse>({
    queryKey: entitiesQueryKey,
    queryFn: () =>
      searchOntologyEntities({
        q: entitySearch || undefined,
        entity_type: entityTypeFilter !== 'all' ? entityTypeFilter : undefined,
        skip: entityPage * PAGE_SIZE,
        limit: PAGE_SIZE,
      }),
    enabled: !!ecosystemId && tab === 'entities',
    placeholderData: keepPreviousData,
  })

  const { data: entityRelationships, isLoading: relationshipsLoading } =
    useQuery<OntologyRelationshipListResponse>({
      queryKey: ['ontology-entity-relationships', ecosystemId, selectedEntityId],
      queryFn: () =>
        getOntologyEntityRelationships(selectedEntityId as number, 'both'),
      enabled: !!ecosystemId && !!selectedEntityId,
    })

  const selectedEntity = useMemo(() => {
    if (!selectedEntityId) return null
    return (
      entitiesData?.results.find((e) => e.id === selectedEntityId) ?? null
    )
  }, [selectedEntityId, entitiesData])

  const totalEntities = entitiesData?.total ?? 0
  const totalEntityPages = useMemo(
    () => Math.max(1, Math.ceil(totalEntities / PAGE_SIZE)),
    [totalEntities],
  )

  const handleEntitySearch = (value: string) => {
    setEntityPage(0)
    setEntitySearch(value)
  }

  const handleEntityTypeChange = (value: string) => {
    setEntityPage(0)
    setEntityTypeFilter(value)
  }

  const refresh = () => {
    qc.invalidateQueries({ queryKey: ['ontology-stats'] })
    qc.invalidateQueries({ queryKey: ['ontology-entity-types'] })
    qc.invalidateQueries({ queryKey: ['ontology-relationship-types'] })
    qc.invalidateQueries({ queryKey: ['ontology-entities'] })
    qc.invalidateQueries({ queryKey: ['ontology-entity-relationships'] })
  }

  // Outgoing = relationships where this entity is the source.
  // Incoming = relationships where this entity is the target.
  const outgoingRels: OntologyRelationship[] = useMemo(() => {
    if (!entityRelationships || !selectedEntityId) return []
    return entityRelationships.relationships.filter(
      (r) => r.source_entity_id === selectedEntityId,
    )
  }, [entityRelationships, selectedEntityId])

  const incomingRels: OntologyRelationship[] = useMemo(() => {
    if (!entityRelationships || !selectedEntityId) return []
    return entityRelationships.relationships.filter(
      (r) => r.target_entity_id === selectedEntityId,
    )
  }, [entityRelationships, selectedEntityId])

  return (
    <Box sx={{ p: 3, bgcolor: 'background.default', color: 'text.primary' }}>
      <DiscoveryPageHeader
        title="Ontology"
        description="Knowledge graph for this ecosystem. Browse entity types, relationship types, and the entities extracted from conversations and documents."
        icon={<AccountTreeIcon />}
        actions={
          <Button
            variant="outlined"
            size="small"
            startIcon={<RefreshIcon />}
            onClick={refresh}
          >
            Refresh
          </Button>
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
                Active Entities
              </Typography>
              <Typography variant="h6">{stats.active_entities}</Typography>
            </Box>
            <Box>
              <Typography variant="caption" color="text.secondary">
                Active Relationships
              </Typography>
              <Typography variant="h6">{stats.active_relationships}</Typography>
            </Box>
            <Box>
              <Typography variant="caption" color="text.secondary">
                Entity Types
              </Typography>
              <Typography variant="h6">{stats.entity_types_defined}</Typography>
            </Box>
            <Box>
              <Typography variant="caption" color="text.secondary">
                Relationship Types
              </Typography>
              <Typography variant="h6">{stats.relationship_types_defined}</Typography>
            </Box>
            <Box>
              <Typography variant="caption" color="text.secondary">
                Verified Entities
              </Typography>
              <Typography variant="h6">{stats.verified_entities}</Typography>
            </Box>
          </Box>
        </Paper>
      )}

      <Box sx={{ mb: 2 }}>
        <GameTabs
          tabs={TABS}
          value={tab}
          onChange={(value) => setTab(value as TabValue)}
          variant="standard"
          agentId="ontology-tabs"
        />
      </Box>

      {tab === 'entity-types' && (
        <EntityTypesTab
          entityTypes={entityTypesData?.entity_types ?? []}
          countsByType={stats?.entities_by_type ?? {}}
        />
      )}

      {tab === 'relationship-types' && (
        <RelationshipTypesTab
          relationshipTypes={relationshipTypesData?.relationship_types ?? []}
          countsByType={stats?.relationships_by_type ?? {}}
        />
      )}

      {tab === 'entities' && (
        <Box>
          <Paper sx={{ p: 2, mb: 3 }}>
            <GameSearchFilterPanel
              searchPlaceholder="Search entities by name..."
              searchValue={entitySearch}
              onSearchChange={handleEntitySearch}
              searchAriaLabel="Search ontology entities"
              filters={[
                {
                  key: 'entity_type',
                  label: 'Entity Type',
                  value: entityTypeFilter,
                  onChange: (value) => handleEntityTypeChange(value as string),
                  options: [
                    { value: 'all', label: 'All Types' },
                    ...((entityTypesData?.entity_types ?? []).map((et) => ({
                      value: et.name,
                      label: et.name,
                    }))),
                  ],
                  width: { xs: 12, sm: 6, md: 4 },
                },
              ]}
              wrapped={false}
            />
          </Paper>

          {entitiesLoading ? (
            <Box sx={{ p: 3, display: 'flex', justifyContent: 'center' }}>
              <LoadingSpinner message="Loading entities..." size="large" />
            </Box>
          ) : entitiesError ? (
            <Box sx={{ p: 3 }}>
              <Typography color="error">
                Error loading entities: {(entitiesErrorObj as Error)?.message ?? 'unknown error'}
              </Typography>
            </Box>
          ) : (
            <>
              <Stack spacing={1.5}>
                {(entitiesData?.results ?? []).map((entity) => (
                  <Paper
                    key={entity.id}
                    onClick={() => setSelectedEntityId(entity.id)}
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
                        setSelectedEntityId(entity.id)
                      }
                    }}
                  >
                    <Box sx={{ display: 'flex', alignItems: 'center', flexWrap: 'wrap', gap: 1, mb: 0.5 }}>
                      <Typography variant="subtitle1" sx={{ fontWeight: 600 }}>
                        {entity.name}
                      </Typography>
                      <GameChip
                        label={entity.entity_type}
                        size="small"
                        color="secondary"
                        variant="outlined"
                      />
                      {entity.is_verified && (
                        <GameChip label="verified" size="small" color="success" variant="outlined" />
                      )}
                      {!entity.is_active && (
                        <GameChip label="archived" size="small" color="warning" variant="outlined" />
                      )}
                    </Box>
                    {entity.description && (
                      <Typography variant="body2" color="text.secondary">
                        {entity.description}
                      </Typography>
                    )}
                  </Paper>
                ))}
              </Stack>

              {(entitiesData?.results.length ?? 0) === 0 && (
                <Box sx={{ textAlign: 'center', py: 8, color: 'text.secondary' }}>
                  <Typography variant="h6" gutterBottom>
                    No entities found
                  </Typography>
                  <Typography variant="body2">
                    {entitySearch || entityTypeFilter !== 'all'
                      ? 'Try adjusting your filters or search query.'
                      : 'Entities will be extracted automatically from conversations and documents.'}
                  </Typography>
                </Box>
              )}

              {totalEntityPages > 1 && (
                <Box sx={{ mt: 3, display: 'flex', justifyContent: 'center' }}>
                  <GamePaginationControls
                    page={entityPage}
                    totalPages={totalEntityPages}
                    onPageChange={setEntityPage}
                    size="sm"
                    styledPageInfo
                    agentId="ontology-entities-pagination"
                  />
                </Box>
              )}
            </>
          )}
        </Box>
      )}

      <Drawer
        anchor="right"
        open={!!selectedEntityId}
        onClose={() => setSelectedEntityId(null)}
        PaperProps={{
          sx: {
            width: { xs: '100%', sm: 480 },
            backgroundColor: 'var(--game-surface-dark)',
            backgroundImage: 'none',
            borderLeft: '1px solid var(--game-border-subtle)',
          },
        }}
      >
        <Box sx={{ p: 3 }}>
          <Box sx={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', mb: 2 }}>
            <Box>
              <Typography variant="overline" color="text.secondary">
                {selectedEntity?.entity_type ?? 'Entity'}
              </Typography>
              <Typography variant="h6">
                {selectedEntity?.name ?? '…'}
              </Typography>
            </Box>
            <IconButton onClick={() => setSelectedEntityId(null)} aria-label="Close">
              <CloseIcon />
            </IconButton>
          </Box>

          {selectedEntity?.description && (
            <Typography variant="body2" color="text.secondary" sx={{ mb: 2 }}>
              {selectedEntity.description}
            </Typography>
          )}

          {selectedEntity && (
            <Box sx={{ display: 'flex', flexWrap: 'wrap', gap: 0.5, mb: 2 }}>
              {selectedEntity.is_verified && (
                <GameChip label="verified" size="small" color="success" />
              )}
              <GameChip
                label={`confidence ${(selectedEntity.confidence ?? 0).toFixed(2)}`}
                size="small"
                variant="outlined"
              />
              {!selectedEntity.is_active && (
                <GameChip label="archived" size="small" color="warning" />
              )}
            </Box>
          )}

          <Divider sx={{ my: 2 }} />

          <Typography variant="overline" color="text.secondary">
            Relationships
          </Typography>

          {relationshipsLoading ? (
            <Box sx={{ p: 3, display: 'flex', justifyContent: 'center' }}>
              <LoadingSpinner message="Loading relationships..." />
            </Box>
          ) : (
            <>
              <Box sx={{ mt: 1 }}>
                <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, mb: 1 }}>
                  <ArrowOutgoingIcon fontSize="small" />
                  <Typography variant="subtitle2">
                    Outgoing ({outgoingRels.length})
                  </Typography>
                </Box>
                {outgoingRels.length === 0 ? (
                  <Typography variant="body2" color="text.secondary" sx={{ ml: 4 }}>
                    None
                  </Typography>
                ) : (
                  <Stack spacing={1} sx={{ ml: 4 }}>
                    {outgoingRels.map((r) => (
                      <RelationshipRow key={r.id} relationship={r} direction="outgoing" />
                    ))}
                  </Stack>
                )}
              </Box>

              <Box sx={{ mt: 3 }}>
                <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, mb: 1 }}>
                  <ArrowIncomingIcon fontSize="small" />
                  <Typography variant="subtitle2">
                    Incoming ({incomingRels.length})
                  </Typography>
                </Box>
                {incomingRels.length === 0 ? (
                  <Typography variant="body2" color="text.secondary" sx={{ ml: 4 }}>
                    None
                  </Typography>
                ) : (
                  <Stack spacing={1} sx={{ ml: 4 }}>
                    {incomingRels.map((r) => (
                      <RelationshipRow key={r.id} relationship={r} direction="incoming" />
                    ))}
                  </Stack>
                )}
              </Box>
            </>
          )}
        </Box>
      </Drawer>
    </Box>
  )
}

// ---------------------------------------------------------------------------
// Subcomponents
// ---------------------------------------------------------------------------

interface EntityTypesTabProps {
  entityTypes: OntologyEntityType[]
  countsByType: Record<string, number>
}

function EntityTypesTab({ entityTypes, countsByType }: EntityTypesTabProps) {
  if (entityTypes.length === 0) {
    return (
      <Box sx={{ textAlign: 'center', py: 8, color: 'text.secondary' }}>
        <Typography variant="h6" gutterBottom>
          No entity types defined
        </Typography>
        <Typography variant="body2">
          Configure an ontology base template in ecosystem settings to define entity types.
        </Typography>
      </Box>
    )
  }

  return (
    <Stack spacing={1.5}>
      {entityTypes.map((et) => (
        <Paper
          key={et.name}
          sx={{
            p: 2,
            border: '1px solid var(--game-border-subtle)',
            backgroundColor: 'var(--game-surface-dark)',
            backgroundImage: 'none',
          }}
        >
          <Box sx={{ display: 'flex', alignItems: 'center', flexWrap: 'wrap', gap: 1, mb: 0.5 }}>
            <Typography variant="subtitle1" sx={{ fontWeight: 600 }}>
              {et.name}
            </Typography>
            <GameChip
              label={`${countsByType[et.name] ?? 0} entities`}
              size="small"
              color="primary"
              variant="outlined"
            />
            {et.extends && (
              <GameChip label={`extends ${et.extends}`} size="small" variant="outlined" />
            )}
          </Box>
          {et.description && (
            <Typography variant="body2" color="text.secondary" sx={{ mb: et.properties?.length ? 1 : 0 }}>
              {et.description}
            </Typography>
          )}
          {(et.properties?.length ?? 0) > 0 && (
            <Box sx={{ display: 'flex', flexWrap: 'wrap', gap: 0.5 }}>
              {et.properties!.map((p) => (
                <GameChip
                  key={p.name}
                  label={`${p.name}${p.required ? '*' : ''}: ${p.type}`}
                  size="small"
                  variant="outlined"
                />
              ))}
            </Box>
          )}
        </Paper>
      ))}
    </Stack>
  )
}

interface RelationshipTypesTabProps {
  relationshipTypes: OntologyRelationshipType[]
  countsByType: Record<string, number>
}

function RelationshipTypesTab({ relationshipTypes, countsByType }: RelationshipTypesTabProps) {
  if (relationshipTypes.length === 0) {
    return (
      <Box sx={{ textAlign: 'center', py: 8, color: 'text.secondary' }}>
        <Typography variant="h6" gutterBottom>
          No relationship types defined
        </Typography>
        <Typography variant="body2">
          Configure an ontology base template in ecosystem settings to define relationship types.
        </Typography>
      </Box>
    )
  }

  return (
    <Stack spacing={1.5}>
      {relationshipTypes.map((rt) => (
        <Paper
          key={rt.name}
          sx={{
            p: 2,
            border: '1px solid var(--game-border-subtle)',
            backgroundColor: 'var(--game-surface-dark)',
            backgroundImage: 'none',
          }}
        >
          <Box sx={{ display: 'flex', alignItems: 'center', flexWrap: 'wrap', gap: 1, mb: 0.5 }}>
            <Typography variant="subtitle1" sx={{ fontWeight: 600 }}>
              {rt.name}
            </Typography>
            <GameChip
              label={`${countsByType[rt.name] ?? 0} relationships`}
              size="small"
              color="primary"
              variant="outlined"
            />
          </Box>
          {rt.description && (
            <Typography variant="body2" color="text.secondary" sx={{ mb: 1 }}>
              {rt.description}
            </Typography>
          )}
          <Typography variant="caption" color="text.secondary">
            {rt.domain ?? '*'} → {rt.range ?? '*'}
          </Typography>
        </Paper>
      ))}
    </Stack>
  )
}

interface RelationshipRowProps {
  relationship: OntologyRelationship
  direction: 'outgoing' | 'incoming'
}

function RelationshipRow({ relationship, direction }: RelationshipRowProps) {
  const otherId =
    direction === 'outgoing'
      ? relationship.target_entity_id
      : relationship.source_entity_id
  return (
    <Box
      sx={{
        display: 'flex',
        alignItems: 'center',
        gap: 1,
        flexWrap: 'wrap',
        py: 0.5,
      }}
    >
      <GameChip
        label={relationship.relationship_type}
        size="small"
        color="secondary"
        variant="outlined"
      />
      <Typography variant="body2" color="text.secondary">
        {direction === 'outgoing' ? '→ entity' : '← entity'} #{otherId}
      </Typography>
      <Typography variant="caption" color="text.secondary">
        confidence {(relationship.confidence ?? 0).toFixed(2)}
      </Typography>
    </Box>
  )
}
