import type { SurfaceContext, VisibilityGated } from './context'

/**
 * Surface foundation — generic visibility.
 *
 * One predicate gates every list of declarative pieces in the family: editor
 * sections, list columns/filters, detail sections, dashboard sections. Hidden
 * pieces are neither rendered nor (for editors) validated — visibility and
 * variant-aware validation are the same predicate.
 *
 * Pure (no React) so it is unit-testable in isolation.
 */
export function visibleItems<T extends VisibilityGated<E>, E = unknown>(
  items: readonly T[],
  ctx: SurfaceContext<E>,
): T[] {
  return items.filter((item) => !item.visibleWhen || item.visibleWhen(ctx))
}
