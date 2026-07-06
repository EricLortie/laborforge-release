
export { AuthenticatedEditorPage } from './AuthenticatedEditorPage'
export type { AuthenticatedEditorPageProps } from './AuthenticatedEditorPage'

export { AuthenticatedSectionCard } from './AuthenticatedSectionCard'
export type { AuthenticatedSectionCardProps } from './AuthenticatedSectionCard'

// Shared surface foundation (see docs/architecture/AUTHENTICATED_ENGINE_FAMILY.md)
export {
  visibleItems,
  describeFields,
  getCellRenderer,
  registerCellRenderer,
} from './surface'
export type {
  SurfaceContext,
  SurfaceViewer,
  VisibilityGated,
  SurfaceKind,
  SurfaceDescriptor,
  DescribedField,
  DescribedColumn,
  DescribedFilter,
  DescribedAction,
  DescribedMetric,
  DescribedOption,
  CellRenderer,
} from './surface'

// Schema-driven editor framework (see docs/architecture/AUTHENTICATED_EDITOR_FRAMEWORK.md)
export {
  SchemaEditor,
  visibleSections,
  validateField,
  validateSchema,
  describeEditorSchema,
} from './schemaEditor'
export type {
  SchemaEditorProps,
  EditorContext,
  EditorValues,
  EditorSchema,
  EditorSectionSpec,
  EditorCustomSectionProps,
  ValidationResult,
} from './schemaEditor'

// Schema-driven list engine (see docs/architecture/AUTHENTICATED_ENGINE_FAMILY.md)
export {
  SchemaList,
  visibleColumns,
  columnValue,
  resolveFilterOptions,
  applySearch,
  applyFilters,
  applySort,
  paginate,
  deriveRows,
  describeListSchema,
} from './schemaList'
export type {
  SchemaListProps,
  ListSchema,
  ListContext,
  ListEditorConfig,
  ColumnSpec,
  FilterSpec,
  ActionSpec,
  DerivedRows,
} from './schemaList'
