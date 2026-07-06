import { ResourceReferenceCollection, ResourceUrlCollection } from './resourceReferences'
/**
 * Timeline Event Types
 * 
 * Standardized types for timeline events with guaranteed fields.
 * All timeline events should conform to this interface.
 */



/**
 * Standardized timeline event interface.
 * 
 * All timeline events must have these core fields:
 * - displayName: Always present (aliased if needed)
 * - resourceRefs: Standardized resource references
 * - urls: Direct URLs to related resources
 * 
 * This eliminates the need for null checks and fallback logic
 * throughout timeline components.
 */
export interface StandardizedTimelineEvent {
  // Core fields (always present)
  eventId: string;
  displayName: string;  // Always present (aliased)
  category: string;
  eventType: string;
  timestamp: string;
  status: string;
  
  // Optional but standardized
  summary?: string;
  durationMs?: number;
  depth: number;
  
  // Resource references (standardized)
  resourceRefs: ResourceReferenceCollection;
  
  // Direct URLs (always present if resource exists)
  urls: ResourceUrlCollection;
  
  // Metadata (raw, for advanced use)
  metadata?: Record<string, any>;
  agentSnapshot?: Record<string, any>;
  
  // Additional event fields
  ecosystemId: number;
  agentId?: number;
  parentEventId?: string;
  rootEventId?: string;
  sourceType?: string;
  sourceId?: number;
  traceId?: string;
  spanId?: string;
  createdAt: string;
}

/**
 * Transform API response to standardized timeline event.
 * 
 * Converts the API response format to the standardized interface,
 * ensuring all fields are present and properly formatted.
 * 
 * @param apiEvent - Event from API response
 * @param ecosystemSlug - Ecosystem slug for URL building
 * @returns Standardized timeline event
 */
export function transformToStandardizedEvent(
  apiEvent: any,
  ecosystemSlug: string
): StandardizedTimelineEvent {
  // Extract resource references from API response
  const resourceRefs: ResourceReferenceCollection = {};
  const urls: ResourceUrlCollection = {};
  
  const apiResourceRefs = apiEvent.resource_refs || {};
  
  // Transform each resource reference
  Object.keys(apiResourceRefs).forEach((key) => {
    const ref = apiResourceRefs[key];
    if (ref) {
      resourceRefs[key as keyof ResourceReferenceCollection] = {
        type: ref.type || key,
        id: ref.id,
        slug: ref.slug,
        displayName: ref.displayName || ref.display_name || `Unknown ${key}`,
        summary: ref.summary,
        urlPath: ref.urlPath || ref.url_path,
      };
      
      // Build URL from reference
      if (ref.urlPath || ref.url_path) {
        const urlPath = ref.urlPath || ref.url_path;
        if (urlPath) {
          urls[key as keyof ResourceUrlCollection] = `/ecosystem/${ecosystemSlug}/${urlPath}`;
        }
      }
    }
  });
  
  // Build event detail URL
  urls.event = `/ecosystem/${ecosystemSlug}/timeline?event=${apiEvent.event_id}`;
  
  return {
    eventId: apiEvent.event_id,
    displayName: apiEvent.display_name || apiEvent.title || apiEvent.event_type.replace(/_/g, ' ').replace(/\b\w/g, (l: string) => l.toUpperCase()),
    category: apiEvent.category,
    eventType: apiEvent.event_type,
    timestamp: apiEvent.timestamp,
    status: apiEvent.status,
    summary: apiEvent.summary,
    durationMs: apiEvent.duration_ms,
    depth: apiEvent.depth || 0,
    resourceRefs,
    urls,
    metadata: apiEvent.metadata || {},
    agentSnapshot: apiEvent.agent_snapshot,
    ecosystemId: apiEvent.ecosystem_id,
    agentId: apiEvent.agent_id,
    parentEventId: apiEvent.parent_event_id,
    rootEventId: apiEvent.root_event_id,
    sourceType: apiEvent.source_type,
    sourceId: apiEvent.source_id,
    traceId: apiEvent.trace_id,
    spanId: apiEvent.span_id,
    createdAt: apiEvent.created_at,
  };
}

