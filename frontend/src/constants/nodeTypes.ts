import type { NodeCategory, NodeTypeMetadata } from '../types/workflows'
/**
 * Node Type Metadata
 * 
 * Defines all 23 workflow node types with their metadata,
 * configuration schemas, and visual properties.
 * 
 * This serves as the single source of truth for:
 * - Node palette rendering
 * - Node component selection
 * - Configuration form generation
 * - Validation rules
 */



// ─── Category Colors ────────────────────────────────────────────────

export const CATEGORY_COLORS: Record<NodeCategory, string> = {
  triggers: '#9c27b0',      // Purple - Workflow & Automation
  agents: '#2196f3',        // Blue - Interaction & Communication
  ai_services: '#e91e63',   // Pink - AI Services
  data_sources: '#4caf50',  // Green - Content & Data
  transformations: '#00bcd4', // Cyan - Data Processing (transformations are data processing)
  io: '#f44336',            // Red - Actions & Outputs
  control_flow: '#00bcd4',  // Cyan - Data Processing (logic/control flow)
  system: '#ff9800',        // Orange - Infrastructure (system/monitoring/logs)
};

// ─── Category Icons ────────────────────────────────────────────────

export const CATEGORY_ICONS: Record<NodeCategory, string> = {
  triggers: '⚡',
  agents: '🤖',
  ai_services: '🧠',
  data_sources: '📊',
  transformations: '🔄',
  io: '💾',
  control_flow: '🔀',
  system: '⚙️',
};

// ─── Node Type Definitions ──────────────────────────────────────────

export const NODE_TYPES: Record<string, NodeTypeMetadata> = {
  // ─── TRIGGERS ───────────────────────────────────────────────────
  
  schedule_trigger: {
    type: 'schedule_trigger',
    category: 'triggers',
    label: 'Schedule Trigger',
    description: 'Trigger workflow on a schedule (cron)',
    icon: '⏰',
    color: CATEGORY_COLORS.triggers,
    config_schema: {
      cron_expression: {
        type: 'string',
        label: 'Cron Expression',
        description: 'Cron schedule (e.g., "0 9 * * *" for daily at 9am)',
        required: true,
        placeholder: '0 9 * * *',
      },
      timezone: {
        type: 'select',
        label: 'Timezone',
        description: 'Timezone for schedule',
        required: false,
        default: 'UTC',
        options: [
          { label: 'UTC', value: 'UTC' },
          { label: 'US/Eastern', value: 'America/New_York' },
          { label: 'US/Central', value: 'America/Chicago' },
          { label: 'US/Mountain', value: 'America/Denver' },
          { label: 'US/Pacific', value: 'America/Los_Angeles' },
          { label: 'Europe/London', value: 'Europe/London' },
          { label: 'Europe/Paris', value: 'Europe/Paris' },
          { label: 'Europe/Berlin', value: 'Europe/Berlin' },
          { label: 'Europe/Madrid', value: 'Europe/Madrid' },
          { label: 'Europe/Rome', value: 'Europe/Rome' },
          { label: 'Asia/Tokyo', value: 'Asia/Tokyo' },
          { label: 'Asia/Shanghai', value: 'Asia/Shanghai' },
          { label: 'Asia/Hong_Kong', value: 'Asia/Hong_Kong' },
          { label: 'Asia/Singapore', value: 'Asia/Singapore' },
          { label: 'Asia/Dubai', value: 'Asia/Dubai' },
          { label: 'Australia/Sydney', value: 'Australia/Sydney' },
          { label: 'Australia/Melbourne', value: 'Australia/Melbourne' },
          { label: 'Pacific/Auckland', value: 'Pacific/Auckland' },
        ],
      },
    },
  },

  manual_trigger: {
    type: 'manual_trigger',
    category: 'triggers',
    label: 'Manual Trigger',
    description: 'Manually triggered workflow',
    icon: '▶️',
    color: CATEGORY_COLORS.triggers,
    config_schema: {
      require_confirmation: {
        type: 'boolean',
        label: 'Require Confirmation',
        description: 'Ask for confirmation before running',
        required: false,
        default: false,
      },
    },
  },

  webhook_trigger: {
    type: 'webhook_trigger',
    category: 'triggers',
    label: 'Webhook Trigger',
    description: 'Trigger via HTTP webhook',
    icon: '🌐',
    color: CATEGORY_COLORS.triggers,
    config_schema: {
      webhook_path: {
        type: 'string',
        label: 'Webhook Path',
        description: 'Custom webhook path (optional)',
        required: false,
        placeholder: '/webhook/my-workflow',
      },
      authentication: {
        type: 'select',
        label: 'Authentication',
        description: 'Webhook authentication method',
        required: true,
        default: 'none',
        options: [
          { label: 'None', value: 'none' },
          { label: 'API Key', value: 'api_key' },
          { label: 'Bearer Token', value: 'bearer' },
        ],
      },
    },
  },

  event_trigger: {
    type: 'event_trigger',
    category: 'triggers',
    label: 'Event Trigger',
    description: 'Trigger on system events',
    icon: '📡',
    color: CATEGORY_COLORS.triggers,
    config_schema: {
      event_type: {
        type: 'select',
        label: 'Event Type',
        description: 'Type of event to listen for',
        required: true,
        options: [
          { label: 'Document Created', value: 'document.created' },
          { label: 'Document Updated', value: 'document.updated' },
          { label: 'Task Completed', value: 'task.completed' },
          { label: 'Agent Response', value: 'agent.response' },
        ],
      },
      filter_expression: {
        type: 'string',
        label: 'Filter Expression',
        description: 'Optional filter (JSONPath)',
        required: false,
        placeholder: '$.document.type == "pdf"',
      },
    },
  },

  // ─── AGENTS ─────────────────────────────────────────────────────

  agent_call: {
    type: 'agent_call',
    category: 'agents',
    label: 'Agent Call',
    description: 'Call an AI agent with a message',
    icon: '🤖',
    color: CATEGORY_COLORS.agents,
    config_schema: {
      agent_id: {
        type: 'select',
        label: 'Agent',
        description: 'Select agent to call',
        required: true,
        options: [], // Populated from ecosystem
      },
      user_message: {
        type: 'textarea',
        label: 'User Message',
        description: 'Message to send (supports {{state.key}})',
        required: true,
        placeholder: '{{state.input}}',
      },
      system_prompt_override: {
        type: 'textarea',
        label: 'System Prompt Override',
        description: 'Override agent system prompt (optional)',
        required: false,
      },
      temperature: {
        type: 'number',
        label: 'Temperature',
        description: 'Sampling temperature (0.0 - 2.0)',
        required: false,
        default: 0.7,
        min: 0,
        max: 2,
        step: 0.1,
      },
      max_tokens: {
        type: 'number',
        label: 'Max Tokens',
        description: 'Maximum response tokens',
        required: false,
        placeholder: 1000,
      },
      output_key: {
        type: 'string',
        label: 'Output Key',
        description: 'Key to store response in state.data',
        required: true,
        default: 'agent_response',
      },
    },
  },

  agent_stream: {
    type: 'agent_stream',
    category: 'agents',
    label: 'Agent Stream',
    description: 'Stream agent response in real-time',
    icon: '💬',
    color: CATEGORY_COLORS.agents,
    config_schema: {
      agent_id: {
        type: 'select',
        label: 'Agent',
        description: 'Select agent to call',
        required: true,
        options: [],
      },
      user_message: {
        type: 'textarea',
        label: 'User Message',
        description: 'Message to send (supports {{state.key}})',
        required: true,
        placeholder: '{{state.input}}',
      },
      output_key: {
        type: 'string',
        label: 'Output Key',
        description: 'Key to store response in state.data',
        required: true,
        default: 'agent_response',
      },
    },
  },

  multi_agent_debate: {
    type: 'multi_agent_debate',
    category: 'agents',
    label: 'Multi-Agent Debate',
    description: 'Multiple agents debate a topic',
    icon: '👥',
    color: CATEGORY_COLORS.agents,
    config_schema: {
      agent_ids: {
        type: 'multiselect',
        label: 'Agents',
        description: 'Select agents to participate',
        required: true,
        options: [],
      },
      topic: {
        type: 'textarea',
        label: 'Debate Topic',
        description: 'Topic for agents to debate',
        required: true,
        placeholder: '{{state.question}}',
      },
      rounds: {
        type: 'number',
        label: 'Rounds',
        description: 'Number of debate rounds',
        required: true,
        default: 3,
        min: 1,
        max: 10,
      },
      output_key: {
        type: 'string',
        label: 'Output Key',
        description: 'Key to store debate results',
        required: true,
        default: 'debate_results',
      },
    },
  },

  // ─── DATA SOURCES ───────────────────────────────────────────────

  http_request: {
    type: 'http_request',
    category: 'data_sources',
    label: 'HTTP Request',
    description: 'Make HTTP API request',
    icon: '🌐',
    color: CATEGORY_COLORS.data_sources,
    config_schema: {
      url: {
        type: 'string',
        label: 'URL',
        description: 'Request URL (supports {{state.key}})',
        required: true,
        placeholder: 'https://api.example.com/data',
      },
      method: {
        type: 'select',
        label: 'Method',
        description: 'HTTP method',
        required: true,
        default: 'GET',
        options: [
          { label: 'GET', value: 'GET' },
          { label: 'POST', value: 'POST' },
          { label: 'PUT', value: 'PUT' },
          { label: 'PATCH', value: 'PATCH' },
          { label: 'DELETE', value: 'DELETE' },
        ],
      },
      headers: {
        type: 'json',
        label: 'Headers',
        description: 'Request headers (JSON)',
        required: false,
        placeholder: '{"Authorization": "Bearer {{state.token}}"}',
      },
      body: {
        type: 'json',
        label: 'Body',
        description: 'Request body (JSON)',
        required: false,
        placeholder: '{"key": "{{state.value}}"}',
      },
      output_key: {
        type: 'string',
        label: 'Output Key',
        description: 'Key to store response',
        required: true,
        default: 'http_response',
      },
    },
  },

  database_query: {
    type: 'database_query',
    category: 'data_sources',
    label: 'Database Query',
    description: 'Query database',
    icon: '🗄️',
    color: CATEGORY_COLORS.data_sources,
    config_schema: {
      query: {
        type: 'textarea',
        label: 'SQL Query',
        description: 'SQL query to execute (supports {{state.key}})',
        required: true,
        placeholder: 'SELECT * FROM users WHERE id = {{state.user_id}}',
      },
      output_key: {
        type: 'string',
        label: 'Output Key',
        description: 'Key to store query results',
        required: true,
        default: 'query_results',
      },
    },
  },

  file_read: {
    type: 'file_read',
    category: 'data_sources',
    label: 'File Read',
    description: 'Read file from active file storage provider',
    icon: '📁',
    color: CATEGORY_COLORS.data_sources,
    config_schema: {
      file_path: {
        type: 'string',
        label: 'File Path',
        description: 'Path to file (supports {{state.key}})',
        required: true,
        placeholder: 'documents/report.pdf',
      },
      provider_override: {
        type: 'select',
        label: 'File Storage Provider',
        description: 'Override default file storage provider (optional)',
        required: false,
        options: [],
        placeholder: 'Use Ecosystem Default',
      },
      encoding: {
        type: 'select',
        label: 'Encoding',
        description: 'File encoding',
        required: false,
        default: 'utf-8',
        options: [
          { label: 'UTF-8', value: 'utf-8' },
          { label: 'Binary', value: 'binary' },
        ],
      },
      output_key: {
        type: 'string',
        label: 'Output Key',
        description: 'Key to store file contents',
        required: true,
        default: 'file_contents',
      },
    },
  },

  vector_search: {
    type: 'vector_search',
    category: 'data_sources',
    label: 'Vector Search',
    description: 'Search vector database with advanced filtering and score thresholds',
    icon: '🔍',
    color: CATEGORY_COLORS.data_sources,
    config_schema: {
      query: {
        type: 'textarea',
        label: 'Search Query',
        description: 'Search query (supports {{state.key}})',
        required: true,
        placeholder: '{{state.search_query}}',
      },
      collection_name: {
        type: 'select',
        label: 'Collection',
        description: 'Collection to search (optional)',
        required: false,
        options: [],
        placeholder: 'Select collection',
      },
      top_k: {
        type: 'number',
        label: 'Max Results',
        description: 'Maximum number of results to return',
        required: false,
        default: 5,
        min: 1,
        max: 100,
      },
      filter: {
        type: 'textarea',
        label: 'Metadata Filter (JSON)',
        description: 'Filter results by metadata (e.g., {"author": "John", "year": 2024})',
        required: false,
        placeholder: '{"category": "technology"}',
      },
      score_threshold: {
        type: 'number',
        label: 'Min Similarity Score',
        description: 'Minimum similarity score (0.0-1.0, e.g., 0.7 for 70% match)',
        required: false,
        placeholder: '0.7',
        min: 0.0,
        max: 1.0,
        step: 0.1,
      },
      include_metadata: {
        type: 'boolean',
        label: 'Include Metadata',
        description: 'Include document metadata in results',
        required: false,
        default: true,
      },
      provider_override: {
        type: 'select',
        label: 'Vector Storage Provider',
        description: 'Override default vector storage provider (optional)',
        required: false,
        options: [],
        placeholder: 'Use Ecosystem Default',
      },
      output_key: {
        type: 'string',
        label: 'Output Key',
        description: 'Key to store search results',
        required: false,
        default: 'search_results',
      },
    },
  },

  mcp_tool_call: {
    type: 'mcp_tool_call',
    category: 'data_sources',
    label: 'MCP Tool Call',
    description: 'Call MCP server tool',
    icon: '🔧',
    color: CATEGORY_COLORS.data_sources,
    config_schema: {
      tool_name: {
        type: 'select',
        label: 'Tool',
        description: 'Select MCP tool',
        required: true,
        options: [],
      },
      parameters: {
        type: 'json',
        label: 'Parameters',
        description: 'Tool parameters (JSON)',
        required: false,
        placeholder: '{"param": "{{state.value}}"}',
      },
      output_key: {
        type: 'string',
        label: 'Output Key',
        description: 'Key to store tool result',
        required: true,
        default: 'tool_result',
      },
    },
  },

  // ─── TRANSFORMATIONS ────────────────────────────────────────────

  json_transform: {
    type: 'json_transform',
    category: 'transformations',
    label: 'JSON Transform',
    description: 'Transform JSON data with JSONPath',
    icon: '🔄',
    color: CATEGORY_COLORS.transformations,
    config_schema: {
      input_key: {
        type: 'string',
        label: 'Input Key',
        description: 'Key to read from state.data',
        required: true,
        placeholder: 'api_response',
      },
      transform_expression: {
        type: 'textarea',
        label: 'Transform Expression',
        description: 'JSONPath or JMESPath expression',
        required: true,
        placeholder: '$.data[*].{id: id, name: name}',
      },
      output_key: {
        type: 'string',
        label: 'Output Key',
        description: 'Key to store transformed data',
        required: true,
        default: 'transformed_data',
      },
    },
  },

  text_process: {
    type: 'text_process',
    category: 'transformations',
    label: 'Text Process',
    description: 'Process and transform text',
    icon: '📝',
    color: CATEGORY_COLORS.transformations,
    config_schema: {
      input_key: {
        type: 'string',
        label: 'Input Key',
        description: 'Key to read from state.data',
        required: true,
        placeholder: 'text_input',
      },
      operation: {
        type: 'select',
        label: 'Operation',
        description: 'Text operation to perform',
        required: true,
        options: [
          { label: 'Uppercase', value: 'uppercase' },
          { label: 'Lowercase', value: 'lowercase' },
          { label: 'Trim', value: 'trim' },
          { label: 'Replace', value: 'replace' },
          { label: 'Extract', value: 'extract' },
          { label: 'Split', value: 'split' },
        ],
      },
      parameters: {
        type: 'json',
        label: 'Parameters',
        description: 'Operation parameters (JSON)',
        required: false,
        placeholder: '{"pattern": "\\d+", "replacement": "X"}',
      },
      output_key: {
        type: 'string',
        label: 'Output Key',
        description: 'Key to store processed text',
        required: true,
        default: 'processed_text',
      },
    },
  },

  data_merge: {
    type: 'data_merge',
    category: 'transformations',
    label: 'Data Merge',
    description: 'Merge multiple data sources',
    icon: '🔗',
    color: CATEGORY_COLORS.transformations,
    config_schema: {
      input_keys: {
        type: 'string',
        label: 'Input Keys',
        description: 'Comma-separated keys to merge',
        required: true,
        placeholder: 'data1, data2, data3',
      },
      merge_strategy: {
        type: 'select',
        label: 'Merge Strategy',
        description: 'How to merge data',
        required: true,
        default: 'shallow',
        options: [
          { label: 'Shallow Merge', value: 'shallow' },
          { label: 'Deep Merge', value: 'deep' },
          { label: 'Array Concat', value: 'concat' },
        ],
      },
      output_key: {
        type: 'string',
        label: 'Output Key',
        description: 'Key to store merged data',
        required: true,
        default: 'merged_data',
      },
    },
  },

  template_render: {
    type: 'template_render',
    category: 'transformations',
    label: 'Template Render',
    description: 'Render template with data',
    icon: '📋',
    color: CATEGORY_COLORS.transformations,
    config_schema: {
      template: {
        type: 'textarea',
        label: 'Template',
        description: 'Template string (supports {{state.key}})',
        required: true,
        placeholder: 'Hello {{state.name}}, your order {{state.order_id}} is ready!',
      },
      output_key: {
        type: 'string',
        label: 'Output Key',
        description: 'Key to store rendered text',
        required: true,
        default: 'rendered_text',
      },
    },
  },

  // ─── I/O OPERATIONS ─────────────────────────────────────────────

  file_write: {
    type: 'file_write',
    category: 'io',
    label: 'File Write',
    description: 'Write content to active file storage provider',
    icon: '💾',
    color: CATEGORY_COLORS.io,
    config_schema: {
      content_key: {
        type: 'string',
        label: 'Content Key',
        description: 'Key to read content from state',
        required: true,
        placeholder: 'file_contents',
      },
      file_path: {
        type: 'string',
        label: 'File Path',
        description: 'Path to write file (supports {{state.key}})',
        required: true,
        placeholder: 'output/{{state.filename}}.txt',
      },
      provider_override: {
        type: 'select',
        label: 'File Storage Provider',
        description: 'Override default file storage provider (optional)',
        required: false,
        options: [],
        placeholder: 'Use Ecosystem Default',
      },
      encoding: {
        type: 'select',
        label: 'Encoding',
        description: 'File encoding',
        required: false,
        default: 'utf-8',
        options: [
          { label: 'UTF-8', value: 'utf-8' },
        ],
      },
    },
  },

  http_response: {
    type: 'http_response',
    category: 'io',
    label: 'HTTP Response',
    description: 'Send HTTP response (for webhooks)',
    icon: '📤',
    color: CATEGORY_COLORS.io,
    config_schema: {
      status_code: {
        type: 'select',
        label: 'Status Code',
        description: 'HTTP status code',
        required: true,
        default: 200,
        options: [
          { label: '200 OK', value: 200 },
          { label: '201 Created', value: 201 },
          { label: '204 No Content', value: 204 },
          { label: '400 Bad Request', value: 400 },
          { label: '401 Unauthorized', value: 401 },
          { label: '403 Forbidden', value: 403 },
          { label: '404 Not Found', value: 404 },
          { label: '500 Internal Server Error', value: 500 },
          { label: '502 Bad Gateway', value: 502 },
          { label: '503 Service Unavailable', value: 503 },
        ],
      },
      body_key: {
        type: 'string',
        label: 'Body Key',
        description: 'Key to read response body from state.data',
        required: true,
        placeholder: 'response_data',
      },
      headers: {
        type: 'json',
        label: 'Headers',
        description: 'Response headers (JSON)',
        required: false,
        placeholder: '{"Content-Type": "application/json"}',
      },
    },
  },

  email_send: {
    type: 'email_send',
    category: 'io',
    label: 'Email Send',
    description: 'Send email notification',
    icon: '📧',
    color: CATEGORY_COLORS.io,
    config_schema: {
      to: {
        type: 'string',
        label: 'To',
        description: 'Recipient email (supports {{state.key}})',
        required: true,
        placeholder: '{{state.user_email}}',
      },
      subject: {
        type: 'string',
        label: 'Subject',
        description: 'Email subject (supports {{state.key}})',
        required: true,
        placeholder: 'Your report is ready',
      },
      body_key: {
        type: 'string',
        label: 'Body Key',
        description: 'Key to read email body from state.data',
        required: true,
        placeholder: 'email_body',
      },
    },
  },

  notification: {
    type: 'notification',
    category: 'io',
    label: 'Notification',
    description: 'Send in-app notification',
    icon: '🔔',
    color: CATEGORY_COLORS.io,
    config_schema: {
      user_id: {
        type: 'string',
        label: 'User ID',
        description: 'User to notify (supports {{state.key}})',
        required: true,
        placeholder: '{{state.user_id}}',
      },
      title: {
        type: 'string',
        label: 'Title',
        description: 'Notification title',
        required: true,
        placeholder: 'Workflow Complete',
      },
      message_key: {
        type: 'string',
        label: 'Message Key',
        description: 'Key to read message from state.data',
        required: true,
        placeholder: 'notification_message',
      },
      priority: {
        type: 'select',
        label: 'Priority',
        description: 'Notification priority',
        required: false,
        default: 'normal',
        options: [
          { label: 'Low', value: 'low' },
          { label: 'Normal', value: 'normal' },
          { label: 'High', value: 'high' },
        ],
      },
    },
  },

  // ─── CONTROL FLOW ───────────────────────────────────────────────

  conditional: {
    type: 'conditional',
    category: 'control_flow',
    label: 'Conditional',
    description: 'Branch based on condition',
    icon: '🔀',
    color: CATEGORY_COLORS.control_flow,
    config_schema: {
      condition: {
        type: 'textarea',
        label: 'Condition',
        description: 'Boolean expression (supports {{state.key}})',
        required: true,
        placeholder: '{{state.score}} > 0.8',
      },
    },
  },

  loop: {
    type: 'loop',
    category: 'control_flow',
    label: 'Loop',
    description: 'Iterate over collection',
    icon: '🔁',
    color: CATEGORY_COLORS.control_flow,
    config_schema: {
      collection_key: {
        type: 'string',
        label: 'Collection Key',
        description: 'Key to read collection from state.data',
        required: true,
        placeholder: 'items',
      },
      item_key: {
        type: 'string',
        label: 'Item Key',
        description: 'Key to store current item',
        required: true,
        default: 'current_item',
      },
      max_iterations: {
        type: 'number',
        label: 'Max Iterations',
        description: 'Maximum iterations (safety limit)',
        required: false,
        default: 100,
        min: 1,
        max: 1000,
      },
    },
  },

  parallel: {
    type: 'parallel',
    category: 'control_flow',
    label: 'Parallel',
    description: 'Execute branches in parallel',
    icon: '⚡',
    color: CATEGORY_COLORS.control_flow,
    config_schema: {
      max_concurrency: {
        type: 'number',
        label: 'Max Concurrency',
        description: 'Maximum parallel executions',
        required: false,
        default: 5,
        min: 1,
        max: 20,
      },
    },
  },

  wait: {
    type: 'wait',
    category: 'control_flow',
    label: 'Wait',
    description: 'Pause execution',
    icon: '⏸️',
    color: CATEGORY_COLORS.control_flow,
    config_schema: {
      duration_seconds: {
        type: 'number',
        label: 'Duration (seconds)',
        description: 'How long to wait',
        required: true,
        default: 5,
        min: 1,
        max: 3600,
      },
    },
  },

  // ─── SYSTEM ─────────────────────────────────────────────────────

  task_create: {
    type: 'task_create',
    category: 'system',
    label: 'Task Create',
    description: 'Create scheduled task',
    icon: '📅',
    color: CATEGORY_COLORS.system,
    config_schema: {
      task_name: {
        type: 'string',
        label: 'Task Name',
        description: 'Name for the task',
        required: true,
        placeholder: 'Process Report',
      },
      function_name: {
        type: 'string',
        label: 'Function Name',
        description: 'Function to execute',
        required: true,
        placeholder: 'process_report',
      },
      schedule: {
        type: 'string',
        label: 'Schedule',
        description: 'Cron schedule (optional)',
        required: false,
        placeholder: '0 9 * * *',
      },
      parameters_key: {
        type: 'string',
        label: 'Parameters Key',
        description: 'Key to read parameters from state.data',
        required: false,
        placeholder: 'task_params',
      },
    },
  },

  log: {
    type: 'log',
    category: 'system',
    label: 'Log',
    description: 'Log message',
    icon: '📝',
    color: CATEGORY_COLORS.system,
    config_schema: {
      level: {
        type: 'select',
        label: 'Level',
        description: 'Log level',
        required: true,
        default: 'info',
        options: [
          { label: 'Debug', value: 'debug' },
          { label: 'Info', value: 'info' },
          { label: 'Warning', value: 'warning' },
          { label: 'Error', value: 'error' },
        ],
      },
      message: {
        type: 'textarea',
        label: 'Message',
        description: 'Log message (supports {{state.key}})',
        required: true,
        placeholder: 'Processing {{state.item_count}} items',
      },
    },
  },

  metrics: {
    type: 'metrics',
    category: 'system',
    label: 'Metrics',
    description: 'Record metrics',
    icon: '📊',
    color: CATEGORY_COLORS.system,
    config_schema: {
      metric_name: {
        type: 'string',
        label: 'Metric Name',
        description: 'Name of the metric',
        required: true,
        placeholder: 'workflow.execution.time',
      },
      value_key: {
        type: 'string',
        label: 'Value Key',
        description: 'Key to read metric value from state.data',
        required: true,
        placeholder: 'execution_time',
      },
      tags: {
        type: 'json',
        label: 'Tags',
        description: 'Metric tags (JSON)',
        required: false,
        placeholder: '{"workflow": "{{state.workflow_id}}"}',
      },
    },
  },

  workflow_input: {
    type: 'workflow_input',
    category: 'system',
    label: 'Workflow Input',
    description: 'Entry point for workflow',
    icon: '📥',
    color: CATEGORY_COLORS.system,
    config_schema: {
      input_schema: {
        type: 'json',
        label: 'Input Schema',
        description: 'Expected input parameters',
        required: false,
        placeholder: '{"param1": "string", "param2": "integer"}',
      },
    },
  },

  workflow_output: {
    type: 'workflow_output',
    category: 'system',
    label: 'Workflow Output',
    description: 'Exit point for workflow',
    icon: '📤',
    color: CATEGORY_COLORS.system,
    config_schema: {
      output_key: {
        type: 'string',
        label: 'Output Key',
        description: 'Key to return from state',
        required: false,
        placeholder: 'result',
      },
    },
  },

  function: {
    type: 'function',
    category: 'transformations',
    label: 'Function Call',
    description: 'Execute custom Python function',
    icon: '⚙️',
    color: CATEGORY_COLORS.transformations,
    config_schema: {
      function: {
        type: 'string',
        label: 'Function Path',
        description: 'Full Python path to function',
        required: true,
        placeholder: 'modules.custom.my_function',
      },
      arguments: {
        type: 'json',
        label: 'Arguments',
        description: 'Function arguments (JSON)',
        required: false,
        placeholder: '{"arg1": "{{state.value}}"}',
      },
      output_key: {
        type: 'string',
        label: 'Output Key',
        description: 'Key to store function result',
        required: true,
        default: 'function_result',
      },
    },
  },

  // ─── RESOURCE MANAGEMENT NODES ──────────────────────────────────────

  request_self_assessment: {
    type: 'request_self_assessment',
    category: 'system',
    label: 'Request Self-Assessment',
    description: 'Ask agent to self-report action cost',
    icon: '🤔',
    color: CATEGORY_COLORS.system,
    config_schema: {
      agent_id: {
        type: 'string',
        label: 'Agent ID',
        description: 'Agent to assess',
        required: true,
        placeholder: '{{input.agent_id}}',
      },
      action_context: {
        type: 'json',
        label: 'Action Context',
        description: 'Context for assessment',
        required: true,
        placeholder: '{{input.action_details}}',
      },
      output_key: {
        type: 'string',
        label: 'Output Key',
        description: 'Key to store assessment',
        required: false,
        default: 'self_assessment',
      },
    },
  },

  validate_cost_assessment: {
    type: 'validate_cost_assessment',
    category: 'system',
    label: 'Validate Assessment',
    description: 'Judge validates agent assessment',
    icon: '⚖️',
    color: CATEGORY_COLORS.system,
    config_schema: {
      assessment_id: {
        type: 'string',
        label: 'Assessment ID',
        description: 'Assessment to validate',
        required: true,
        placeholder: '{{assessment.id}}',
      },
      self_assessed_cost: {
        type: 'number',
        label: 'Self-Assessed Cost',
        description: 'Agent\'s reported cost',
        required: true,
        placeholder: '{{self_assessment.cost}}',
      },
      output_key: {
        type: 'string',
        label: 'Output Key',
        description: 'Key to store validation',
        required: false,
        default: 'validation',
      },
    },
  },

  check_cost_patterns: {
    type: 'check_cost_patterns',
    category: 'system',
    label: 'Check Patterns',
    description: 'Detect suspicious cost patterns',
    icon: '🔍',
    color: CATEGORY_COLORS.system,
    config_schema: {
      agent_id: {
        type: 'string',
        label: 'Agent ID',
        description: 'Agent to check',
        required: true,
        placeholder: '{{input.agent_id}}',
      },
      current_cost: {
        type: 'number',
        label: 'Current Cost',
        description: 'Cost to analyze',
        required: true,
        placeholder: '{{self_assessment.cost}}',
      },
      output_key: {
        type: 'string',
        label: 'Output Key',
        description: 'Key to store pattern check',
        required: false,
        default: 'pattern_check',
      },
    },
  },

  record_and_deduct_cost: {
    type: 'record_and_deduct_cost',
    category: 'system',
    label: 'Record & Deduct Cost',
    description: 'Finalize cost and update quota',
    icon: '💰',
    color: CATEGORY_COLORS.system,
    config_schema: {
      agent_id: {
        type: 'string',
        label: 'Agent ID',
        description: 'Agent to update',
        required: true,
        placeholder: '{{input.agent_id}}',
      },
      assessment_id: {
        type: 'string',
        label: 'Assessment ID',
        description: 'Assessment record',
        required: true,
        placeholder: '{{assessment.id}}',
      },
      final_cost: {
        type: 'number',
        label: 'Final Cost',
        description: 'Validated cost',
        required: true,
        placeholder: '{{validation.validated_cost}}',
      },
      output_key: {
        type: 'string',
        label: 'Output Key',
        description: 'Key to store result',
        required: false,
        default: 'result',
      },
    },
  },

  release_action_slot: {
    type: 'release_action_slot',
    category: 'system',
    label: 'Release Action Slot',
    description: 'Release concurrency slot',
    icon: '🔓',
    color: CATEGORY_COLORS.system,
    config_schema: {
      agent_id: {
        type: 'string',
        label: 'Agent ID',
        description: 'Agent to release slot for',
        required: true,
        placeholder: '{{input.agent_id}}',
      },
      assessment_id: {
        type: 'string',
        label: 'Assessment ID',
        description: 'Assessment record',
        required: true,
        placeholder: '{{assessment.id}}',
      },
      output_key: {
        type: 'string',
        label: 'Output Key',
        description: 'Key to store release result',
        required: false,
        default: 'slot_release',
      },
    },
  },

  // ─── PROVIDER-AWARE NODES (Active Provider Pattern) ──────────────
  
  vector_upsert: {
    type: 'vector_upsert',
    category: 'data_sources',
    label: 'Vector Upsert',
    description: 'Store/update vectors in active vector storage provider with auto-generated collection names',
    icon: '📤',
    color: CATEGORY_COLORS.data_sources,
    config_schema: {
      documents_key: {
        type: 'string',
        label: 'Documents Key',
        description: 'State key containing list of documents to upsert',
        required: true,
        placeholder: 'documents',
      },
      auto_generate_collection: {
        type: 'boolean',
        label: 'Auto-generate Collection Name',
        description: 'Automatically generate collection name based on embedding model and context',
        required: false,
        default: true,
      },
      collection_name: {
        type: 'string',
        label: 'Collection Name',
        description: 'Explicit collection name (leave empty for auto-generation)',
        required: false,
        placeholder: 'Leave empty to auto-generate',
      },
      agent_id: {
        type: 'number',
        label: 'Agent ID',
        description: 'Agent context for collection naming (optional)',
        required: false,
        placeholder: '{{state.agent_id}}',
      },
      conversation_id: {
        type: 'number',
        label: 'Conversation ID',
        description: 'Conversation context for collection naming (optional)',
        required: false,
        placeholder: '{{state.conversation_id}}',
      },
      embedding_model: {
        type: 'select',
        label: 'Embedding Model',
        description: 'Override default embedding model (optional)',
        required: false,
        options: [],
        placeholder: 'Use Ecosystem Default',
      },
      provider_override: {
        type: 'select',
        label: 'Vector Storage Provider',
        description: 'Override default vector storage provider (optional)',
        required: false,
        options: [],
        placeholder: 'Use Ecosystem Default',
      },
      batch_size: {
        type: 'number',
        label: 'Batch Size',
        description: 'Number of documents to upsert per batch',
        required: false,
        default: 100,
      },
      output_key: {
        type: 'string',
        label: 'Output Key',
        description: 'Key to store upsert result',
        required: false,
        default: 'upsert_result',
      },
    },
  },

  document_process: {
    type: 'document_process',
    category: 'data_sources',
    label: 'Document Process',
    description: 'Full document processing pipeline (file → chunks → vectors) with auto-generated collections',
    icon: '📄',
    color: CATEGORY_COLORS.data_sources,
    config_schema: {
      file_path: {
        type: 'string',
        label: 'File Path',
        description: 'Path to document (supports {{state.key}})',
        required: true,
        placeholder: 'imports/{{state.filename}}',
      },
      auto_generate_collection: {
        type: 'boolean',
        label: 'Auto-generate Collection Name',
        description: 'Automatically generate collection name based on context',
        required: false,
        default: true,
      },
      collection_name: {
        type: 'string',
        label: 'Collection Name',
        description: 'Explicit collection name (leave empty for auto-generation)',
        required: false,
        placeholder: 'Leave empty to auto-generate',
      },
      agent_id: {
        type: 'number',
        label: 'Agent ID',
        description: 'Agent context for collection naming (optional)',
        required: false,
        placeholder: '{{state.agent_id}}',
      },
      conversation_id: {
        type: 'number',
        label: 'Conversation ID',
        description: 'Conversation context for collection naming (optional)',
        required: false,
        placeholder: '{{state.conversation_id}}',
      },
      embedding_model: {
        type: 'select',
        label: 'Embedding Model',
        description: 'Override default embedding model (optional)',
        required: false,
        options: [],
        placeholder: 'Use Ecosystem Default',
      },
      chunking_strategy: {
        type: 'select',
        label: 'Chunking Strategy',
        description: 'How to chunk the document',
        required: false,
        default: 'smart',
        options: [
          { value: 'smart', label: 'Smart' },
          { value: 'fixed_size', label: 'Fixed Size' },
          { value: 'semantic', label: 'Semantic' },
          { value: 'paragraph', label: 'Paragraph' },
        ],
      },
      chunk_size: {
        type: 'number',
        label: 'Chunk Size',
        description: 'Chunk size for fixed_size strategy',
        required: false,
        default: 1000,
      },
      chunk_overlap: {
        type: 'number',
        label: 'Chunk Overlap',
        description: 'Chunk overlap for fixed_size strategy',
        required: false,
        default: 200,
      },
      file_provider_override: {
        type: 'select',
        label: 'File Storage Provider',
        description: 'Override default file storage provider (optional)',
        required: false,
        options: [],
        placeholder: 'Use Ecosystem Default',
      },
      vector_provider_override: {
        type: 'select',
        label: 'Vector Storage Provider',
        description: 'Override default vector storage provider (optional)',
        required: false,
        options: [],
        placeholder: 'Use Ecosystem Default',
      },
      output_key: {
        type: 'string',
        label: 'Output Key',
        description: 'Key to store processing result',
        required: false,
        default: 'processing_result',
      },
    },
  },

  // ─── AI SERVICE NODES ─────────────────────────────────────────────────

  web_search: {
    type: 'web_search',
    category: 'ai_services',
    label: 'Web Search',
    description: 'Search the web using Tavily API',
    icon: '🔍',
    color: CATEGORY_COLORS.ai_services,
    config_schema: {
      query_key: {
        type: 'string',
        label: 'Query Key',
        description: 'State key containing search query',
        required: false,
        placeholder: 'query',
      },
      query: {
        type: 'string',
        label: 'Direct Query',
        description: 'Direct search query (alternative to query_key)',
        required: false,
        placeholder: 'What is LangGraph?',
      },
      max_results: {
        type: 'number',
        label: 'Max Results',
        description: 'Maximum number of search results',
        required: false,
        default: 5,
      },
      output_key: {
        type: 'string',
        label: 'Output Key',
        description: 'Key to store search results',
        required: false,
        default: 'search_results',
      },
    },
  },

  text_to_speech: {
    type: 'text_to_speech',
    category: 'ai_services',
    label: 'Text to Speech',
    description: 'Convert text to speech audio',
    icon: '🔊',
    color: CATEGORY_COLORS.ai_services,
    config_schema: {
      text_key: {
        type: 'string',
        label: 'Text Key',
        description: 'State key containing text to convert',
        required: false,
        placeholder: 'text',
      },
      text: {
        type: 'string',
        label: 'Direct Text',
        description: 'Direct text to convert (alternative to text_key)',
        required: false,
        placeholder: 'Hello, world!',
      },
      voice: {
        type: 'select',
        label: 'Voice',
        description: 'Voice to use for speech',
        required: false,
        options: [],
        placeholder: 'Select voice',
      },
      output_key: {
        type: 'string',
        label: 'Output Key',
        description: 'Key to store audio file path',
        required: false,
        default: 'audio_file',
      },
    },
  },

  speech_to_text: {
    type: 'speech_to_text',
    category: 'ai_services',
    label: 'Speech to Text',
    description: 'Transcribe audio to text',
    icon: '🎤',
    color: CATEGORY_COLORS.ai_services,
    config_schema: {
      audio_key: {
        type: 'string',
        label: 'Audio Key',
        description: 'State key containing audio file path',
        required: false,
        placeholder: 'audio_file',
      },
      audio_path: {
        type: 'string',
        label: 'Direct Audio Path',
        description: 'Direct path to audio file (alternative to audio_key)',
        required: false,
        placeholder: '/path/to/audio.wav',
      },
      language: {
        type: 'string',
        label: 'Language',
        description: 'Language code for transcription',
        required: false,
        placeholder: 'en',
      },
      output_key: {
        type: 'string',
        label: 'Output Key',
        description: 'Key to store transcription',
        required: false,
        default: 'transcription',
      },
    },
  },

  slack_notification: {
    type: 'slack_notification',
    category: 'ai_services',
    label: 'Slack Notification',
    description: 'Send notification to Slack',
    icon: '💬',
    color: CATEGORY_COLORS.ai_services,
    config_schema: {
      message_key: {
        type: 'string',
        label: 'Message Key',
        description: 'State key containing message',
        required: false,
        placeholder: 'message',
      },
      message: {
        type: 'string',
        label: 'Direct Message',
        description: 'Direct message text (alternative to message_key)',
        required: false,
        placeholder: 'Workflow completed successfully',
      },
      webhook_url: {
        type: 'string',
        label: 'Webhook URL',
        description: 'Slack webhook URL (optional, uses ecosystem config if not provided)',
        required: false,
        placeholder: 'https://hooks.slack.com/services/...',
      },
      output_key: {
        type: 'string',
        label: 'Output Key',
        description: 'Key to store notification result',
        required: false,
        default: 'notification_result',
      },
    },
  },

  code_execution: {
    type: 'code_execution',
    category: 'ai_services',
    label: 'Code Execution ⚠️',
    description: '⚠️ ADMIN ONLY: Execute Python code in sandboxed environment',
    icon: '⚙️',
    color: CATEGORY_COLORS.ai_services,
    restricted: true,
    required_role: 'superuser',
    security_level: 'high',
    config_schema: {
      code_key: {
        type: 'string',
        label: 'Code Key',
        description: 'State key containing Python code',
        required: false,
        placeholder: 'code',
      },
      code: {
        type: 'string',
        label: 'Direct Code',
        description: 'Direct Python code (alternative to code_key)',
        required: false,
        placeholder: 'result = 2 + 2',
      },
      allowed_imports: {
        type: 'string',
        label: 'Allowed Imports',
        description: 'Comma-separated list of allowed modules',
        required: false,
        default: 'json,math,datetime,re',
      },
      input_keys: {
        type: 'string',
        label: 'Input Keys',
        description: 'Comma-separated state keys to pass as variables',
        required: false,
        placeholder: 'x,y,z',
      },
      timeout: {
        type: 'number',
        label: 'Timeout (seconds)',
        description: 'Execution timeout',
        required: false,
        default: 30,
      },
      output_key: {
        type: 'string',
        label: 'Output Key',
        description: 'Key to store execution result',
        required: false,
        default: 'code_result',
      },
    },
  },
};

// ─── Helper Functions ───────────────────────────────────────────────

/**
 * Get node types by category
 */
export function getNodeTypesByCategory(category: NodeCategory): NodeTypeMetadata[] {
  return Object.values(NODE_TYPES).filter((node) => node.category === category);
}

/**
 * Get all categories with their node counts
 */
export function getCategoriesWithCounts(): Array<{ category: NodeCategory; count: number }> {
  const counts = new Map<NodeCategory, number>();
  
  Object.values(NODE_TYPES).forEach((node) => {
    counts.set(node.category, (counts.get(node.category) || 0) + 1);
  });
  
  return Array.from(counts.entries()).map(([category, count]) => ({
    category,
    count,
  }));
}

/**
 * Map backend / compiler node type strings to palette keys used in NODE_TYPES.
 * Keeps discover previews and older saved graphs aligned with the visual catalog.
 */
const WORKFLOW_NODE_TYPE_ALIASES: Record<string, string> = {
  function_call: 'function',
  skill_call: 'mcp_tool_call',
  multi_agent_orchestrator: 'multi_agent_debate',
  mention_based_orchestrator: 'multi_agent_debate',
  multi_agent_participant: 'multi_agent_debate',
  multi_agent_judge: 'multi_agent_debate',
  agent_discovery: 'mcp_tool_call',
  task_spawner: 'task_create',
  switch: 'conditional',
  try_catch: 'conditional',
  retry: 'loop',
  error_handler: 'conditional',
  parallel_map: 'parallel',
  parallel_agents: 'parallel',
  fan_in: 'parallel',
  __parallel_agent_worker: 'parallel',
  call_subworkflow: 'template_render',
  memory_recall: 'vector_search',
  memory_save: 'vector_search',
  memory_context: 'vector_search',
  cache_get: 'json_transform',
  cache_set: 'json_transform',
  cache_invalidate: 'json_transform',
  validate_schema: 'json_transform',
  llm_evaluate: 'web_search',
  approval_gate: 'conditional',
  batch_process: 'parallel',
  checkpoint: 'log',
  restore: 'log',
  event_emit: 'notification',
  queue_publish: 'notification',
  update_database_field: 'database_query',
  generate_avatar: 'code_execution',
  apply_avatar_to_agent: 'code_execution',
  update_avatar_config: 'code_execution',
  agent_self_design: 'code_execution',
}

function humanizeUnknownNodeType(type: string): string {
  return type
    .replace(/_/g, ' ')
    .replace(/\b\w/g, (c) => c.toUpperCase())
}

/**
 * Get node type metadata by type string
 */
export function getNodeTypeMetadata(type: string): NodeTypeMetadata | undefined {
  if (!type) return undefined
  const direct = NODE_TYPES[type]
  if (direct) return direct
  const mappedKey = WORKFLOW_NODE_TYPE_ALIASES[type] as string | undefined
  if (mappedKey && NODE_TYPES[mappedKey]) {
    return NODE_TYPES[mappedKey]
  }
  return {
    type,
    category: 'system',
    label: humanizeUnknownNodeType(type),
    description: 'Workflow node (custom or newer runtime type)',
    icon: '⚙️',
    color: CATEGORY_COLORS.system,
    config_schema: {},
  }
}
