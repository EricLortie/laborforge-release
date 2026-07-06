
/**
 * Ecosystem Constants
 * 
 * Centralized configuration for ecosystem identification.
 * The admin ecosystem is always ID 1 with slug 'admin'.
 */

// Admin ecosystem configuration
export const ADMIN_ECOSYSTEM_ID = 1;
export const ADMIN_ECOSYSTEM_SLUG = 'admin';

/**
 * Check if the given ecosystem is the admin ecosystem.
 * 
 * @param ecosystemId - Ecosystem ID to check
 * @param ecosystemSlug - Ecosystem slug to check (optional, for additional verification)
 * @returns True if this is the admin ecosystem
 */
export function isAdminEcosystem(
  ecosystemId?: number | null,
  ecosystemSlug?: string | null
): boolean {
  if (ecosystemId !== undefined && ecosystemId !== null) {
    return ecosystemId === ADMIN_ECOSYSTEM_ID;
  }
  if (ecosystemSlug !== undefined && ecosystemSlug !== null) {
    return ecosystemSlug === ADMIN_ECOSYSTEM_SLUG;
  }
  return false;
}

/**
 * Check if the user can perform admin-only actions.
 * Requires both superuser status AND being in the admin ecosystem.
 * 
 * @param isSuperuser - Whether the user is a superuser
 * @param ecosystemId - Current ecosystem ID
 * @returns True if user can perform admin actions
 */
export function canPerformAdminActions(
  isSuperuser: boolean,
  ecosystemId?: number | null
): boolean {
  return isSuperuser && isAdminEcosystem(ecosystemId);
}


