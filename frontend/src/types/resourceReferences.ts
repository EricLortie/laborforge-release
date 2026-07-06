import { ResourceReference, ResourceType } from '../utils/resourceUrls'
/**
 * Resource Reference Types
 * 
 * Shared TypeScript types for resource references across the application.
 * These types ensure consistency in how resources are referenced and linked.
 */



/**
 * Standardized resource reference structure.
 * 
 * All resources should be referenced through this interface to ensure
 * consistency in display names, URLs, and linking.
 */
export interface StandardizedResourceReference extends ResourceReference {
  type: ResourceType;
  id: string | number;
  slug?: string;
  displayName: string;
  summary?: string;
  urlPath?: string;
}

/**
 * Collection of resource references for an event or object.
 * 
 * Used in timeline events, API responses, and component props.
 */
export interface ResourceReferenceCollection {
  agent?: StandardizedResourceReference;
  ecosystem?: StandardizedResourceReference;
  conversation?: StandardizedResourceReference;
  task?: StandardizedResourceReference;
  memory?: StandardizedResourceReference;
  content?: StandardizedResourceReference;
  workflow?: StandardizedResourceReference;
  user?: StandardizedResourceReference;
}

/**
 * URL collection for an event or object.
 * 
 * Provides direct URLs to related resources, always including
 * the ecosystem slug prefix.
 */
export interface ResourceUrlCollection {
  agent?: string;
  conversation?: string;
  task?: string;
  memory?: string;
  content?: string;
  workflow?: string;
  user?: string;
  event?: string;  // Link to event detail page
  ecosystem?: string;
}

