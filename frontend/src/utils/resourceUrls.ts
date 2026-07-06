/**
 * Resource URL Builder Utilities
 *
 * Centralized URL generation for all resource types in LaborForge.
 * Handles the inconsistency between slugs (agents, ecosystems) and IDs (conversations, tasks, etc.)
 *
 * Supports both subdomain-based routing (production) and path-based routing (development):
 * - Subdomain: admin.laborforge.io/dashboard -> "/dashboard"
 * - Path: localhost:3000/ecosystem/admin/dashboard -> "/ecosystem/admin/dashboard"
 *
 * Routing mode is configurable via VITE_ROUTING_MODE environment variable.
 * All resource linking should use these functions to ensure consistency.
 */

import {
  getEcosystemFromHost,
  buildEcosystemUrl,
  getRoutingConfig,
} from './ecosystemFromHost';

export type ResourceType =
  | 'agent'
  | 'conversation'
  | 'task'
  | 'memory'
  | 'content'
  | 'ecosystem'
  | 'workflow'
  | 'user'
  // Discovery-catalog entities — their only detail surface is the public
  // /discover shell, so these resolve to absolute, ecosystem-independent paths.
  | 'skill'
  | 'job'
  | 'project';

/** Catalog types whose detail page lives on the global public /discover surface. */
const DISCOVERY_CATALOG_TYPES: ReadonlySet<ResourceType> = new Set(['skill', 'job', 'project']);

/** Map a discovery-catalog type to its /discover path. */
function discoveryCatalogPath(type: ResourceType, id: string | number): string {
  const segment = type === 'project' ? 'projects' : `${type}s`;
  return `/discover/${segment}/${id}`;
}

export interface ResourceReference {
  type: ResourceType;
  id: string | number;
  slug?: string;  // Present for agents/ecosystems
  displayName: string;
  summary?: string;
  urlPath?: string;  // Relative URL path (without /ecosystem/{slug} prefix)
}

export interface ResourceUrlOptions {
  useSlug?: boolean;  // For agents/ecosystems, use slug in URL
  queryParams?: Record<string, string>;
  /**
   * Force path-based routing even on subdomain.
   * Useful for cross-ecosystem navigation.
   */
  forcePathRouting?: boolean;
}

/**
 * Build the ecosystem-relative path (without /ecosystem/{slug} prefix).
 * Used internally for subdomain routing where paths are root-relative.
 *
 * @param type - Resource type
 * @param id - Resource ID or slug
 * @param useSlug - Whether to use slug instead of ID
 * @returns Root-relative path like "/agent/{agentSlug}"
 */
function buildRelativePath(
  type: ResourceType,
  id: string | number,
  useSlug: boolean = false
): string {
  if (type === 'agent') {
    const identifier = useSlug && typeof id === 'string' ? id : id;
    return `/agent/${identifier}`;
  } else if (type === 'conversation') {
    return `/conversation/${id}`;
  } else if (type === 'task') {
    return `/tasks/${id}`;
  } else if (type === 'memory') {
    return `/memories?memory=${id}`;
  } else if (type === 'content') {
    return `/content/${id}`;
  } else if (type === 'workflow') {
    return `/workflows/${id}`;
  } else if (type === 'user') {
    // Users are global, not ecosystem-scoped
    return `/users/${id}`;
  } else if (DISCOVERY_CATALOG_TYPES.has(type)) {
    // Absolute global discovery path (no ecosystem prefix).
    return discoveryCatalogPath(type, id);
  } else if (type === 'ecosystem') {
    // Ecosystem navigation is handled separately
    return `/`;
  } else {
    console.warn(`Unknown resource type for URL building: ${type}`);
    return `/${type}/${id}`;
  }
}

/**
 * Build a cross-ecosystem URL for subdomain routing.
 *
 * @param ecosystemSlug - Target ecosystem slug
 * @param relativePath - Path within the ecosystem
 * @returns Full URL with subdomain
 */
function buildCrossEcosystemUrl(ecosystemSlug: string, relativePath: string): string {
  const config = getRoutingConfig();
  const currentHost = window.location.hostname.toLowerCase();
  const protocol = window.location.protocol;
  const port = window.location.port;

  // Determine which domain to use
  let targetDomain: string;

  if (currentHost.endsWith(`.${config.localDomain}`) || currentHost === config.localDomain) {
    targetDomain = config.localDomain;
  } else {
    targetDomain = config.platformDomain;
  }

  const portSuffix = port && port !== '80' && port !== '443' ? `:${port}` : '';
  return `${protocol}//${ecosystemSlug}.${targetDomain}${portSuffix}${relativePath}`;
}

/**
 * Build standardized URL for any resource type.
 *
 * Handles slug vs ID logic internally based on resource type.
 * Automatically detects subdomain vs path routing:
 * - Subdomain (production): Returns root-relative paths like "/agent/{slug}"
 * - Path (development): Returns full paths like "/ecosystem/{ecosystemSlug}/agent/{slug}"
 *
 * For cross-ecosystem navigation (linking to a different ecosystem than current),
 * use buildEcosystemUrl() from ecosystemFromHost.ts instead.
 *
 * @param type - Resource type
 * @param id - Resource ID or slug
 * @param ecosystemSlug - Ecosystem slug (required for most resources)
 * @param options - Optional configuration
 * @returns Full URL path like "/ecosystem/{slug}/agent/{agentSlug}" or "/agent/{agentSlug}" (subdomain)
 */
export function buildResourceUrl(
  type: ResourceType,
  id: string | number,
  ecosystemSlug: string,
  options?: ResourceUrlOptions
): string {
  const { useSlug = false, queryParams, forcePathRouting = false } = options || {};

  // Special case: ecosystem navigation goes to a different ecosystem
  if (type === 'ecosystem') {
    // For ecosystem links, use buildEcosystemUrl which handles subdomain navigation
    return buildEcosystemUrl(String(id), '/');
  }

  // Special case: discovery-catalog entities are global — absolute /discover path,
  // never prefixed with an ecosystem.
  if (DISCOVERY_CATALOG_TYPES.has(type)) {
    let path = discoveryCatalogPath(type, id);
    if (queryParams && Object.keys(queryParams).length > 0) {
      path += `?${new URLSearchParams(queryParams).toString()}`;
    }
    return path;
  }

  // Get the relative path (without ecosystem prefix)
  let relativePath = buildRelativePath(type, id, useSlug);

  // Determine routing mode
  const hostInfo = getEcosystemFromHost();
  const useSubdomainRouting = !hostInfo.usePathRouting && !forcePathRouting;

  // Build full path based on routing mode
  let path: string;
  if (useSubdomainRouting) {
    // Subdomain routing: root-relative path
    // Check if we're on the same ecosystem
    if (hostInfo.slug === ecosystemSlug) {
      path = relativePath;
    } else {
      // Cross-ecosystem link on subdomain - need to redirect to different subdomain
      path = buildCrossEcosystemUrl(ecosystemSlug, relativePath);
    }
  } else {
    // Path routing: include ecosystem prefix
    path = `/ecosystem/${ecosystemSlug}${relativePath}`;
  }

  // Add query parameters if provided (handle existing query params)
  if (queryParams && Object.keys(queryParams).length > 0) {
    const params = new URLSearchParams(queryParams);
    const separator = path.includes('?') ? '&' : '?';
    path += `${separator}${params.toString()}`;
  }

  return path;
}

/**
 * Get display name for any resource type with fallback chain.
 *
 * Fallback order:
 * 1. name (for agents, ecosystems, users)
 * 2. title (for conversations, content)
 * 3. description (for tasks)
 * 4. category (for memory)
 * 5. "ResourceType #{id}" (final fallback)
 *
 * @param type - Resource type
 * @param data - Resource data object with potential name/title/description fields
 * @returns Display name (always present)
 */
export function getResourceDisplayName(
  type: ResourceType,
  data: {
    name?: string;
    title?: string;
    description?: string;
    category?: string;
    slug?: string;
    id: string | number;
  }
): string {
  // Try name first (agents, ecosystems, users)
  if (data.name) {
    return data.name;
  }

  // Try title (conversations, content)
  if (data.title) {
    return data.title;
  }

  // Try description (tasks)
  if (data.description) {
    // Truncate long descriptions
    if (data.description.length > 80) {
      return data.description.substring(0, 80) + '...';
    }
    return data.description;
  }

  // Try category (memory)
  if (data.category) {
    return `${type === 'memory' ? 'Memory' : type}: ${data.category}`;
  }

  // Final fallback: "ResourceType #{id}"
  const typeLabel = type.charAt(0).toUpperCase() + type.slice(1);
  return `${typeLabel} #${data.id}`;
}

/**
 * Build URL from a ResourceReference object.
 *
 * Convenience function that uses the reference's urlPath if available,
 * otherwise builds URL from type and id.
 *
 * Supports both subdomain and path routing automatically.
 *
 * @param ref - ResourceReference object
 * @param ecosystemSlug - Ecosystem slug
 * @param options - Optional URL options
 * @returns Full URL path
 */
export function buildUrlFromReference(
  ref: ResourceReference,
  ecosystemSlug: string,
  options?: ResourceUrlOptions
): string {
  const hostInfo = getEcosystemFromHost();
  const useSubdomainRouting = !hostInfo.usePathRouting && !options?.forcePathRouting;

  // If urlPath is provided, transform it based on routing mode
  if (ref.urlPath) {
    // Remove any leading ecosystem prefix if present
    let cleanPath = ref.urlPath;
    const ecosystemPrefixMatch = cleanPath.match(/^\/?(?:ecosystem|ecosystems)\/[^/]+(.*)$/);
    if (ecosystemPrefixMatch) {
      cleanPath = ecosystemPrefixMatch[1] || '/';
    }

    // Ensure leading slash
    if (!cleanPath.startsWith('/')) {
      cleanPath = `/${cleanPath}`;
    }

    // Global absolute paths (e.g. /discover/...) are ecosystem-independent —
    // return them verbatim without prefixing an ecosystem.
    if (cleanPath.startsWith('/discover/')) {
      return cleanPath;
    }

    if (useSubdomainRouting && hostInfo.slug === ecosystemSlug) {
      // On same ecosystem subdomain, use root-relative path
      return cleanPath;
    } else if (useSubdomainRouting) {
      // Cross-ecosystem on subdomain - full URL
      return buildCrossEcosystemUrl(ecosystemSlug, cleanPath);
    } else {
      // Path routing - add ecosystem prefix
      return `/ecosystem/${ecosystemSlug}${cleanPath}`;
    }
  }

  // Fall back to building from type and id
  return buildResourceUrl(
    ref.type,
    ref.slug && (ref.type === 'agent' || ref.type === 'ecosystem') ? ref.slug : ref.id,
    ecosystemSlug,
    { ...options, useSlug: !!ref.slug }
  );
}

/**
 * Extract resource reference from API response metadata.
 *
 * Helper to extract standardized resource references from API responses
 * that include resource_refs field.
 *
 * @param metadata - Response metadata object
 * @param resourceType - Type of resource to extract
 * @returns ResourceReference or null if not found
 */
export function extractResourceReference(
  metadata: Record<string, any>,
  resourceType: ResourceType
): ResourceReference | null {
  const resourceRefs = metadata.resource_refs || {};
  const ref = resourceRefs[resourceType];

  if (!ref) {
    return null;
  }

  return {
    type: ref.type || resourceType,
    id: ref.id,
    slug: ref.slug,
    displayName: ref.displayName || ref.display_name || `Unknown ${resourceType}`,
    summary: ref.summary,
    urlPath: ref.urlPath || ref.url_path,
  };
}

/**
 * Transform a URL that may contain numeric ecosystem IDs to use slugs instead.
 *
 * Backend sometimes generates URLs with ecosystem IDs (e.g., /ecosystem/123/...)
 * but the frontend routes expect slugs (e.g., /ecosystem/admin/...).
 *
 * This function detects and transforms such URLs using the provided slug.
 *
 * @param url - URL that may contain ecosystem ID
 * @param ecosystemSlug - Correct ecosystem slug to use
 * @param ecosystemId - Optional ecosystem ID to match (if known)
 * @returns Transformed URL with slug instead of ID
 */
export function transformEcosystemUrl(
  url: string,
  ecosystemSlug: string,
  ecosystemId?: number | string
): string {
  if (!url) return url;

  // Pattern: /ecosystem/{id}/... or /ecosystems/{id}/...
  // where {id} is a numeric value
  const ecosystemIdPattern = /^\/ecosystems?\/(\d+)(\/.*)?$/;
  const match = url.match(ecosystemIdPattern);

  if (match) {
    const matchedId = match[1];
    const rest = match[2] || '';

    // If ecosystemId provided, verify it matches
    if (ecosystemId !== undefined && String(ecosystemId) !== matchedId) {
      console.warn(`URL ecosystem ID ${matchedId} does not match expected ${ecosystemId}`);
    }

    return `/ecosystem/${ecosystemSlug}${rest}`;
  }

  return url;
}

/**
 * Check if a URL contains a numeric ecosystem ID instead of a slug.
 *
 * @param url - URL to check
 * @returns true if URL has numeric ecosystem ID
 */
export function hasNumericEcosystemId(url: string): boolean {
  if (!url) return false;
  return /^\/ecosystems?\/\d+/.test(url);
}
