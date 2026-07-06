
/**
 * Schema Visualizer Types
 *
 * TypeScript interfaces for the schema visualization feature.
 * Mirrors the Pydantic schemas from modules/schemas/schema_viz.py
 */

// ─── Column & Index Types ─────────────────────────────────────────────────────

export interface ColumnInfo {
  name: string;
  type: string;
  nullable: boolean;
  primary_key: boolean;
  foreign_key: boolean;
  default?: string | null;
  autoincrement?: boolean | null;
}

export interface IndexInfo {
  name: string;
  columns: string[];
  unique: boolean;
}

// ─── Table Types ──────────────────────────────────────────────────────────────

export type TableCategory = 'system' | 'ecosystem';

export interface TableSummary {
  name: string;
  category: TableCategory;
  column_count: number;
  primary_key: string[];
  key_columns: string[];
  has_ecosystem_id: boolean;
  columns?: ColumnInfo[];
  indexes?: IndexInfo[];
}

export interface TablePublicSummary {
  name: string;
  category: TableCategory;
  column_count: number;
  has_ecosystem_id: boolean;
}

export interface TableDetail {
  name: string;
  category: TableCategory;
  columns: ColumnInfo[];
  indexes: IndexInfo[];
  primary_key: string[];
  foreign_keys: {
    column: string;
    references_table: string;
    references_column: string;
  }[];
  incoming_relationships: {
    from_table: string;
    from_column: string;
    to_column: string;
  }[];
  outgoing_relationships: {
    to_table: string;
    from_column: string;
    to_column: string;
  }[];
  column_count: number;
  has_ecosystem_id: boolean;
}

// ─── Relationship Types ───────────────────────────────────────────────────────

export interface Relationship {
  id: string;
  source_table: string;
  source_column: string;
  target_table: string;
  target_column: string;
  relationship_type: string;
}

export interface RelationshipPublic {
  id: string;
  source_table: string;
  target_table: string;
  relationship_type: string;
}

// ─── Summary & Response Types ─────────────────────────────────────────────────

export interface SchemaSummary {
  total_tables: number;
  system_tables: number;
  ecosystem_tables: number;
  total_relationships: number;
}

export interface SchemaMetadataResponse {
  tables: TableSummary[];
  relationships: Relationship[];
  summary: SchemaSummary;
}

export interface SchemaPublicResponse {
  tables: TablePublicSummary[];
  relationships: RelationshipPublic[];
  summary: SchemaSummary;
}

// ─── Stats Types ──────────────────────────────────────────────────────────────

export interface TableStats {
  count: number;
  category: TableCategory;
  has_ecosystem_id: boolean;
  error?: string;
}

export interface TableStatsResponse {
  tables: Record<string, TableStats>;
  total_rows: number;
  table_count: number;
  ecosystem_scoped: boolean;
  ecosystem_id?: number | null;
}

// ─── Drift Types ──────────────────────────────────────────────────────────────

export type DriftSeverity = 'high' | 'medium' | 'low';

export interface DriftItem {
  type: string;
  severity: DriftSeverity;
  description: string;
  table?: string;
  column?: string;
  operation?: string;
}

export interface DriftResponse {
  drift_items: DriftItem[];
  has_drift: boolean;
  high_severity_count: number;
  medium_severity_count: number;
  low_severity_count: number;
}

// ─── React Flow Node Types ────────────────────────────────────────────────────

export interface SchemaTableNodeData {
  table: TableSummary;
  stats?: TableStats;
  isExpanded: boolean;
  isHighlighted: boolean;
  onToggleExpand?: () => void;
  onSelect?: () => void;
}

// ─── Filter State Types ───────────────────────────────────────────────────────

export interface SchemaFilterState {
  showSystemTables: boolean;
  showEcosystemTables: boolean;
  searchQuery: string;
  highlightedTable: string | null;
}

// ─── View Mode Types ──────────────────────────────────────────────────────────

export type SchemaViewMode = 'admin' | 'public';

export interface SchemaViewerProps {
  mode: SchemaViewMode;
  onTableSelect?: (tableName: string) => void;
}
