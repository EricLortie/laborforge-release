/**
 * Custom Fields API
 *
 * API functions for managing custom fields on entities.
 * Used by CustomFieldFormModal and other components.
 */

import { api } from './index'

// =============================================================================
// Types
// =============================================================================

export interface FieldOption {
  value: string
  label: string
  color?: string
}

export interface FieldDefinition {
  name: string
  label: string
  description?: string
  type: 'text' | 'textarea' | 'number' | 'select' | 'multi_select' | 'boolean' | 'date' | 'datetime'
  required: boolean
  default?: unknown
  options?: FieldOption[]
  validation?: {
    min?: number
    max?: number
    min_length?: number
    max_length?: number
    pattern?: string
  }
  visibility: string
  ui?: Record<string, unknown>
}

export interface EntityTypeInfo {
  type_name: string
  description?: string
  metadata_column: string
  supports_self_fields: boolean
}

export interface FieldValueResponse {
  success: boolean
  field_name?: string
  value?: unknown
  errors?: string[]
}

// =============================================================================
// API Functions
// =============================================================================

/**
 * Get list of entity types that support custom fields.
 */
export async function getEntityTypes(): Promise<EntityTypeInfo[]> {
  const response = await api.get('/api/custom-fields/entity-types')
  return response.data
}

/**
 * Get field definitions for an entity type.
 */
export async function getFieldDefinitions(
  entityType: string,
  includeInherited = true
): Promise<FieldDefinition[]> {
  const response = await api.get(`/api/custom-fields/definitions/${entityType}`, {
    params: { include_inherited: includeInherited }
  })
  return response.data
}

/**
 * Get a specific field definition.
 */
export async function getFieldDefinition(
  entityType: string,
  fieldName: string
): Promise<FieldDefinition> {
  const response = await api.get(`/api/custom-fields/definitions/${entityType}/${fieldName}`)
  return response.data
}

/**
 * Get all custom field values for an entity.
 */
export async function getEntityFieldValues(
  entityType: string,
  entityId: number
): Promise<Record<string, unknown>> {
  const response = await api.get(`/api/custom-fields/${entityType}/${entityId}`)
  return response.data
}

/**
 * Update multiple custom field values.
 */
export async function setEntityFieldValues(
  entityType: string,
  entityId: number,
  values: Record<string, unknown>
): Promise<FieldValueResponse> {
  const response = await api.patch(`/api/custom-fields/${entityType}/${entityId}`, {
    values
  })
  return response.data
}

/**
 * Set a single custom field value.
 */
export async function setFieldValue(
  entityType: string,
  entityId: number,
  fieldName: string,
  value: unknown
): Promise<FieldValueResponse> {
  const response = await api.put(
    `/api/custom-fields/${entityType}/${entityId}/${fieldName}`,
    { value }
  )
  return response.data
}

/**
 * Clear a custom field value.
 */
export async function clearFieldValue(
  entityType: string,
  entityId: number,
  fieldName: string
): Promise<FieldValueResponse> {
  const response = await api.delete(
    `/api/custom-fields/${entityType}/${entityId}/${fieldName}`
  )
  return response.data
}

/**
 * Get extraction hints for LLM integration.
 */
export async function getExtractionHints(
  entityType: string
): Promise<Array<Record<string, unknown>>> {
  const response = await api.get(`/api/custom-fields/extraction-hints/${entityType}`)
  return response.data
}

/**
 * Get custom field usage statistics.
 */
export async function getCustomFieldUsage(): Promise<Record<string, unknown>> {
  const response = await api.get('/api/custom-fields/usage')
  return response.data
}
