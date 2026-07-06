import { Edge, Node } from 'reactflow'
/**
 * TypeScript types for LangGraph Workflow System
 * 
 * These types match the backend API models and provide type safety
 * throughout the frontend workflow builder.
 */



// ─── Core Workflow Types ────────────────────────────────────────────

export interface LangGraphWorkflow {
  id: number;
  ecosystem_id: number;
  name: string;
  slug: string;
  description: string | null;
  reactflow_definition: ReactFlowDefinition;
  langgraph_definition: Record<string, any>;
  is_active: boolean;
  is_public: boolean;
  is_system: boolean;  // True if workflow is system-managed and read-only (except fork)
  schedule_cron: string | null;
  timeout_seconds: number;
  max_retries: number;
  version: number;
  created_by_user_id: number | null;
  created_at: string;
  updated_at: string;
  last_executed_at: string | null;
  execution_count: number;
  // Multi-agent workflow fields
  workflow_category?: string;
  conversation_integration?: boolean;
  participant_config?: Record<string, any>;
  // Subworkflow support
  can_be_called_as_subworkflow?: boolean;
  input_schema?: Record<string, any>;
  output_schema?: Record<string, any>;
  // Template fields (Phase 9)
  is_template?: boolean;
  template_category?: string;
  template_description?: string;
  // Fork lineage
  forked_from_id?: number | null;
  fork_depth?: number;
}

export interface ReactFlowDefinition {
  nodes: Node<WorkflowNodeData>[];
  edges: Edge[];
  viewport?: {
    x: number;
    y: number;
    zoom: number;
  };
}

export interface WorkflowNodeData {
  label: string;
  type: string;
  config: Record<string, any>;
  status?: NodeExecutionStatus;
  executionTime?: number;
  error?: string;
}

// ─── Execution Types ────────────────────────────────────────────────

export interface WorkflowExecution {
  id: number;
  workflow_id: number;
  ecosystem_id?: number | null;
  status: ExecutionStatus;
  trigger_type?: string;
  triggered_by_user_id?: number | null;
  input_state?: Record<string, any>;
  output_state?: Record<string, any> | null;
  current_node?: string | null;
  retry_count?: number;
  error_message: string | null;
  started_at: string;
  completed_at: string | null;
  duration_ms?: number | null;
  nodes_executed?: number;
}

export interface WorkflowNodeExecution {
  id: number;
  execution_id: number;
  node_id: string;
  node_type: string;
  status: NodeExecutionStatus;
  input_state: Record<string, any>;
  output_state: Record<string, any> | null;
  error_message: string | null;
  started_at: string;
  completed_at: string | null;
  execution_time_ms: number | null;
  retry_count: number;
}

export type ExecutionStatus = 
  | 'pending'
  | 'running'
  | 'paused'
  | 'completed'
  | 'failed'
  | 'cancelled';

export type NodeExecutionStatus =
  | 'pending'
  | 'running'
  | 'completed'
  | 'failed'
  | 'skipped';

// ─── Execution Events (SSE) ─────────────────────────────────────────

export interface ExecutionEvent {
  execution_id: number;
  status: ExecutionStatus;
  node_id?: string;
  node_status?: NodeExecutionStatus;
  event?: any;
  completed: boolean;
  error?: string;
  pause_reason?: string;
  timestamp?: string;
}

// ─── Node Type Metadata ─────────────────────────────────────────────

export interface NodeTypeMetadata {
  type: string;
  category: NodeCategory;
  label: string;
  description: string;
  icon: string;
  color: string;
  config_schema: NodeConfigSchema;
  restricted?: boolean;
  required_role?: string | null;
  security_level?: string;
  available?: boolean;
  current_user_role?: string;
}

export type NodeCategory =
  | 'triggers'
  | 'agents'
  | 'ai_services'
  | 'data_sources'
  | 'transformations'
  | 'io'
  | 'control_flow'
  | 'system';

export interface NodeConfigSchema {
  [key: string]: NodeConfigField;
}

export interface NodeConfigField {
  type: 'string' | 'number' | 'boolean' | 'select' | 'multiselect' | 'json' | 'textarea';
  label: string;
  description?: string;
  required?: boolean;
  default?: any;
  options?: Array<{ label: string; value: any }>;
  placeholder?: string;
  min?: number;
  max?: number;
  step?: number;
}

// ─── API Request/Response Types ─────────────────────────────────────

export interface WorkflowCreateRequest {
  name: string;
  slug: string;
  description?: string;
  reactflow_definition: ReactFlowDefinition;
  is_active?: boolean;
  schedule_cron?: string;
  timeout_seconds?: number;
  max_retries?: number;
}

export interface WorkflowUpdateRequest extends Partial<WorkflowCreateRequest> {
  version: number;
}

export interface WorkflowExecuteRequest {
  input_state: Record<string, any>;
  checkpoint_id?: string;
}

export interface WorkflowValidationResponse {
  valid: boolean;
  errors: string[];
  warnings: string[];
  workflow_info?: Record<string, any> | null;
}

export interface WorkflowPreExecutionResult {
  valid: boolean;
  errors: string[];
  warnings: string[];
  can_execute: boolean;
  workflow_id: number;
  workflow_name: string;
  runtime_limits?: Record<string, any>;
  viewer_can_execute?: boolean;
  restricted_node_types?: string[];
}

export interface ValidationError {
  node_id?: string;
  edge_id?: string;
  field?: string;
  message: string;
  severity: 'error';
}

export interface ValidationWarning {
  node_id?: string;
  edge_id?: string;
  field?: string;
  message: string;
  severity: 'warning';
}

// ─── Ecosystem Resources ────────────────────────────────────────────

export interface Agent {
  id: number;
  name: string;
  slug: string;
  provider: string;
  model: string;
  system_prompt: string;
  instructions: string;
  tools: string[];
  ecosystem_id: number;
}

export interface Tool {
  id: string;
  name: string;
  description: string;
  category: string;
  config_schema: Record<string, any>;
}

export interface Prompt {
  id: number;
  name: string;
  slug: string;
  content: string;
  variables: string[];
  ecosystem_id: number;
}

export interface VectorProvider {
  id: number;
  name: string;
  provider_type: string;
  collections: string[];
  ecosystem_id: number;
  is_active: boolean;
  is_default: boolean;
  is_public: boolean;
}

export interface FileProvider {
  id: number;
  name: string;
  provider_name: string;
  ecosystem_id: number;
  is_active: boolean;
  is_default: boolean;
  is_public: boolean;
}

// ─── Workflow Store State ───────────────────────────────────────────

export interface WorkflowStoreState {
  // Current workflow
  currentWorkflow: LangGraphWorkflow | null;
  nodes: Node<WorkflowNodeData>[];
  edges: Edge[];

  // UI state
  selectedNode: Node<WorkflowNodeData> | null;
  selectedEdge: Edge | null;
  isExecuting: boolean;
  executionProgress: ExecutionProgress | null;

  // History for undo/redo
  history: Array<{ nodes: Node<WorkflowNodeData>[]; edges: Edge[] }>;
  historyIndex: number;
  canUndo: boolean;
  canRedo: boolean;

  // Validation
  validationErrors: ValidationError[];
  validationWarnings: ValidationWarning[];

  // Resources
  agents: Agent[];
  tools: Tool[];
  prompts: Prompt[];
  vectorProviders: VectorProvider[];
  fileProviders: FileProvider[];
}

export interface ExecutionProgress {
  execution_id: number;
  status: ExecutionStatus;
  total_nodes: number;
  completed_nodes: number;
  current_node_id: string | null;
  events: ExecutionEvent[];
  started_at: string;
  completed_at: string | null;
}

// ─── Workflow Store Actions ────────────────────────────────────────

export interface WorkflowStoreActions {
  // Workflow management
  setWorkflow: (workflow: LangGraphWorkflow | null) => void;
  updateWorkflowMetadata: (metadata: Partial<LangGraphWorkflow>) => void;
  
  // Node management
  addNode: (node: Node<WorkflowNodeData>) => void;
  updateNode: (id: string, data: Partial<WorkflowNodeData>) => void;
  deleteNode: (id: string) => void;
  setNodes: (nodes: Node<WorkflowNodeData>[]) => void;
  
  // Edge management
  addEdge: (edge: Edge) => void;
  deleteEdge: (id: string) => void;
  setEdges: (edges: Edge[]) => void;
  
  // Selection
  selectNode: (node: Node<WorkflowNodeData> | null) => void;
  selectEdge: (edge: Edge | null) => void;
  
  // Execution
  setExecuting: (isExecuting: boolean) => void;
  setExecutionProgress: (progress: ExecutionProgress | null) => void;
  updateNodeStatus: (nodeId: string, status: NodeExecutionStatus, executionTime?: number, error?: string) => void;
  
  // Validation
  setValidationErrors: (errors: ValidationError[]) => void;
  setValidationWarnings: (warnings: ValidationWarning[]) => void;
  
  // Resources
  setAgents: (agents: Agent[]) => void;
  setTools: (tools: Tool[]) => void;
  setPrompts: (prompts: Prompt[]) => void;
  setVectorProviders: (providers: VectorProvider[]) => void;
  setFileProviders: (providers: FileProvider[]) => void;
  
  // Actions
  saveWorkflow: () => Promise<void>;
  executeWorkflow: (inputState: Record<string, any>) => Promise<void>;
  validateWorkflow: () => Promise<void>;
  resetWorkflow: () => void;

  // History (undo/redo)
  pushHistory: () => void;
  undo: () => void;
  redo: () => void;
  clearHistory: () => void;
}

export type WorkflowStore = WorkflowStoreState & WorkflowStoreActions;

// ─── Template Types (Phase 9) ───────────────────────────────────────

export interface WorkflowTemplate extends LangGraphWorkflow {
  is_template: true;
  template_category: string;
  template_description: string;
}

export interface TemplateListItem {
  id: number;
  name: string;
  slug: string;
  description: string | null;
  template_description: string | null;
  template_category: string | null;
  ecosystem_id: number;
  is_own: boolean;
  is_public: boolean;
  workflow_category: string | null;
  node_count: number;
  created_at: string | null;
}

export interface TemplateInstantiateRequest {
  name: string;
  slug?: string;
  description?: string;
  timeout_seconds?: number;
  max_retries?: number;
  schedule_cron?: string;
}

export interface TemplateInstantiateResponse {
  success: boolean;
  workflow_id: number;
  workflow_name: string;
  workflow_slug: string;
  template_id: number;
  template_name: string;
  message: string;
}

export interface PublishTemplateRequest {
  template_category?: string;
  template_description?: string;
}

export interface ShareWorkflowRequest {
  is_public: boolean;
}

// ─── Version Types (Phase 8) ────────────────────────────────────────

export interface WorkflowVersion {
  id: number;
  entity_type: 'workflow';
  entity_id: number;
  version_number: number;
  config_snapshot: Record<string, any>;
  config_hash: string;
  change_summary: string | null;
  created_by_user_id: number | null;
  created_at: string;
  is_deployed: boolean;
  deployed_workspace: string | null;
}

export interface VersionCompareResult {
  version_a: number;
  version_b: number;
  differences: VersionDiff[];
  summary: string;
}

export interface VersionDiff {
  field: string;
  old_value: any;
  new_value: any;
  change_type: 'added' | 'removed' | 'modified';
}

export interface DeployVersionRequest {
  workspace: 'development' | 'staging' | 'production';
  notes?: string;
}

export interface RollbackRequest {
  target_version?: number;
  workspace?: string;
  reason?: string;
}

export interface ForkWorkflowRequest {
  new_name: string;
  new_slug: string;
  target_ecosystem_id?: number;
}

// ─── Metrics Types (Phase 7) ────────────────────────────────────────

export interface WorkflowMetricsSnapshot {
  id: number;
  workflow_id: number;
  period_start: string;
  period_end: string;
  aggregation_level: 'hourly' | 'daily' | 'weekly';
  total_executions: number;
  successful_executions: number;
  failed_executions: number;
  cancelled_executions: number;
  success_rate: number;
  avg_execution_time_ms: number;
  min_execution_time_ms: number;
  max_execution_time_ms: number;
  p50_execution_time_ms: number;
  p95_execution_time_ms: number;
  p99_execution_time_ms: number;
  total_tokens_used: number;
  total_cost_usd: number;
  error_distribution: Record<string, number>;
  node_performance: Record<string, NodePerformanceMetrics>;
}

export interface NodePerformanceMetrics {
  node_type: string;
  execution_count: number;
  avg_time_ms: number;
  failure_rate: number;
}

export interface WorkflowTrends {
  workflow_id: number;
  period: string;
  data_points: TrendDataPoint[];
  summary: TrendSummary;
}

export interface TrendDataPoint {
  timestamp: string;
  executions: number;
  success_rate: number;
  avg_duration_ms: number;
  cost_usd: number;
}

export interface TrendSummary {
  total_executions: number;
  avg_success_rate: number;
  total_cost_usd: number;
  trend_direction: 'up' | 'down' | 'stable';
}

export interface WorkflowHealth {
  workflow_id: number;
  overall_score: number;
  status: 'healthy' | 'degraded' | 'critical' | 'unknown';
  metrics: {
    success_rate: number;
    avg_duration_ms: number;
    error_count_24h: number;
    last_successful_run: string | null;
  };
  issues: HealthIssue[];
}

export interface HealthIssue {
  severity: 'warning' | 'error' | 'critical';
  message: string;
  recommendation: string;
}

/** Item from GET /api/public/ecosystems/{slug}/workflows */
export interface PublicEcosystemWorkflowItem {
  id: number
  slug: string
  name: string
  description: string | null
  tags: string[]
  is_template: boolean
  is_system: boolean
  complexity_rating: number | null
  estimated_cost_per_run: number | null
  required_capabilities: string[]
  can_be_called_as_subworkflow: boolean
  execution_count: number
  fork_count: number
  created_at: string | null
}

export interface PublicEcosystemWorkflowsResponse {
  ecosystem_id: number
  ecosystem_slug: string
  total: number
  skip: number
  limit: number
  results: PublicEcosystemWorkflowItem[]
}
