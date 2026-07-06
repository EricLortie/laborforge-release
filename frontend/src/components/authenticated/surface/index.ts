/**
 * Authenticated surface foundation — shared by every engine in the family
 * (editor / list / detail / dashboard).
 *
 * See docs/architecture/AUTHENTICATED_ENGINE_FAMILY.md.
 */
export type { SurfaceContext, SurfaceViewer, VisibilityGated } from './context'
export { visibleItems } from './visibility'
export type {
  SurfaceKind,
  SurfaceDescriptor,
  DescribedField,
  DescribedColumn,
  DescribedFilter,
  DescribedAction,
  DescribedMetric,
  DescribedOption,
} from './descriptor'
export { describeFields } from './descriptor'
export type { CellRenderer } from './cellRenderers'
export { getCellRenderer, registerCellRenderer } from './cellRenderers'
