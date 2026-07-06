/**
 * Layout intent for discovery cards. Parent surfaces (grid vs carousel) pass this;
 * cards should not infer context from route alone.
 *
 * - `grid`: align peers in dense grids (placeholders for empty optional panels).
 * - `comfortable`: preserve vertical breathing room (hide empty optional panels).
 */
export type DiscoveryCardLayoutMode = 'grid' | 'comfortable'

export type DiscoveryStatusTone = 'success' | 'warning' | 'danger' | 'muted'
