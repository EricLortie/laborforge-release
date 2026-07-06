/**
 * Ontology API client.
 *
 * Backend endpoints (modules/api/ontology.py):
 *   GET    /api/ontology/entity-types               — type list + count
 *   GET    /api/ontology/relationship-types         — type list + count
 *   GET    /api/ontology/entities                   — paginated entities
 *   GET    /api/ontology/entities/{id}              — single entity
 *   GET    /api/ontology/entities/{id}/relationships — outgoing/incoming
 *   GET    /api/ontology/stats                      — counts
 *
 * Multi-tenancy: X-Ecosystem-ID header is injected automatically by the
 * shared `api` axios instance.
 */
import { api } from './index'

// ---------------------------------------------------------------------------
// Types
// ---------------------------------------------------------------------------

export interface OntologyEntityTypeProperty {
  name: string
  type: string
  required?: boolean
  description?: string | null
  format?: string | null
  values?: string[] | null
  default?: unknown
}

export interface OntologyEntityType {
  name: string
  description?: string | null
  extends?: string | null
  properties?: OntologyEntityTypeProperty[]
}

export interface OntologyRelationshipType {
  name: string
  description?: string | null
  domain?: string
  range?: string
}

export interface OntologyEntityTypesResponse {
  entity_types: OntologyEntityType[]
  count: number
}

export interface OntologyRelationshipTypesResponse {
  relationship_types: OntologyRelationshipType[]
  count: number
}

export interface OntologyEntity {
  id: number
  ecosystem_id: number
  ontology_version_id: number | null
  entity_type: string
  name: string
  canonical_name: string
  description: string | null
  properties: Record<string, unknown>
  source_type: string
  source_id: string | null
  source_context: string | null
  extracted_by_agent_id: number | null
  confidence: number
  is_verified: boolean
  verification_notes: string | null
  valid_from: string | null
  valid_to: string | null
  recorded_at: string | null
  created_at: string | null
  updated_at: string | null
  archived_at: string | null
  is_active: boolean
}

export interface OntologyEntitySearchResponse {
  total: number
  skip: number
  limit: number
  results: OntologyEntity[]
}

export interface OntologyRelationship {
  id: number
  ecosystem_id: number
  source_entity_id: number
  target_entity_id: number
  relationship_type: string
  properties: Record<string, unknown>
  source_type: string
  source_id: string | null
  extracted_by_agent_id: number | null
  confidence: number
  is_verified: boolean
  valid_from: string | null
  valid_to: string | null
  recorded_at: string | null
  created_at: string | null
  updated_at: string | null
}

export interface OntologyRelationshipListResponse {
  relationships: OntologyRelationship[]
  count: number
}

export interface OntologyStats {
  ecosystem_id: number
  ontology_enabled: boolean
  ontology_version: string | null
  base_template: string | null
  total_entities: number
  active_entities: number
  archived_entities: number
  verified_entities: number
  total_relationships: number
  active_relationships: number
  entities_by_type: Record<string, number>
  relationships_by_type: Record<string, number>
  entity_types_defined: number
  relationship_types_defined: number
  extraction_config: Record<string, unknown>
}

// ---------------------------------------------------------------------------
// API functions
// ---------------------------------------------------------------------------

export async function getOntologyEntityTypes(): Promise<OntologyEntityTypesResponse> {
  const response = await api.get<OntologyEntityTypesResponse>(
    '/api/ontology/entity-types',
  )
  return response.data
}

export async function getOntologyRelationshipTypes(): Promise<OntologyRelationshipTypesResponse> {
  const response = await api.get<OntologyRelationshipTypesResponse>(
    '/api/ontology/relationship-types',
  )
  return response.data
}

export interface SearchEntitiesParams {
  q?: string
  entity_type?: string
  include_archived?: boolean
  skip?: number
  limit?: number
}

export async function searchOntologyEntities(
  params: SearchEntitiesParams = {},
): Promise<OntologyEntitySearchResponse> {
  const response = await api.get<OntologyEntitySearchResponse>(
    '/api/ontology/entities',
    {
      params: {
        q: params.q ?? '',
        entity_type: params.entity_type,
        include_archived: params.include_archived ?? false,
        skip: params.skip ?? 0,
        limit: params.limit ?? 50,
      },
    },
  )
  return response.data
}

export async function getOntologyEntity(entityId: number): Promise<OntologyEntity> {
  const response = await api.get<OntologyEntity>(`/api/ontology/entities/${entityId}`)
  return response.data
}

export async function getOntologyEntityRelationships(
  entityId: number,
  direction: 'outgoing' | 'incoming' | 'both' = 'both',
): Promise<OntologyRelationshipListResponse> {
  const response = await api.get<OntologyRelationshipListResponse>(
    `/api/ontology/entities/${entityId}/relationships`,
    { params: { direction } },
  )
  return response.data
}

export async function getOntologyStats(): Promise<OntologyStats> {
  const response = await api.get<OntologyStats>('/api/ontology/stats')
  return response.data
}
