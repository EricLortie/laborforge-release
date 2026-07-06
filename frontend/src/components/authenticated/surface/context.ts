/**
 * Surface foundation — render context.
 *
 * `SurfaceContext` is the one context shared by every engine in the authenticated
 * surface family (editor / list / detail / dashboard). It drives variant- and
 * viewer-aware visibility everywhere, so a section/column/field/action that is
 * irrelevant for the current entity variant or viewer simply declares
 * `visibleWhen`.
 *
 * See docs/architecture/AUTHENTICATED_ENGINE_FAMILY.md.
 */

/** Who is looking at the surface — for viewer-aware visibility. */
export interface SurfaceViewer {
  isSuperuser?: boolean
  roles?: string[]
}

export interface SurfaceContext<E = unknown> {
  /**
   * The loaded entity/record. For an editor this is the row being edited (null
   * in create mode); for a detail view it's the record; for a list it is null
   * (the collection is the rows, not a single entity).
   */
  entity: E | null
  /**
   * `create` / `edit` for editors, `view` for read surfaces (list/detail/
   * dashboard). A list surface is always `view`.
   */
  mode: 'create' | 'edit' | 'view'
  /**
   * Variant discriminator (e.g. an agent's computed `agent_class`). This is
   * where entity-type gating lives — anything irrelevant for a variant declares
   * `visibleWhen`.
   */
  variant?: string | null
  ecosystemSlug?: string | null
  viewer?: SurfaceViewer
}

/** Anything carrying an optional visibility predicate over the context. */
export interface VisibilityGated<E = unknown> {
  visibleWhen?: (ctx: SurfaceContext<E>) => boolean
}
