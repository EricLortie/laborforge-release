import type { LangGraphWorkflow, NodeConfigField } from '../../../types/workflows'
/**
 * Field Locking Logic for System Workflows
 * 
 * Determines which fields should be locked based on:
 * 1. Whether the workflow is a system workflow (is_system: true)
 * 2. Whether the field contains template variables ({{...}})
 * 3. Node-specific locking rules
 */



export interface FieldLockConfig {
  isLocked: boolean;
  reason?: string;
  lockedValue?: any;
  allowedInAdvancedMode?: boolean;
}

interface FieldLockRule {
  alwaysLocked: boolean;
  reason: string;
  allowAdvancedEdit: boolean;
}

/**
 * Node-specific locking rules
 * Defines which fields should ALWAYS be locked in system workflows
 */
const NODE_LOCKING_RULES: Record<string, Record<string, FieldLockRule>> = {
  // Python function calls - NEVER allow editing
  'function': {
    'function': {
      alwaysLocked: true,
      reason: 'Python module path cannot be modified in system workflows',
      allowAdvancedEdit: false,
    },
    'arguments': {
      alwaysLocked: true,
      reason: 'Function arguments use runtime templates',
      allowAdvancedEdit: false,
    },
    'output_key': {
      alwaysLocked: true,
      reason: 'Other nodes depend on this output key',
      allowAdvancedEdit: true,
    },
  },
  
  // Conditional logic - controls workflow branching
  'conditional': {
    'condition': {
      alwaysLocked: true,
      reason: 'Condition logic controls workflow branching',
      allowAdvancedEdit: true,
    },
  },
  
  // Resource management nodes - ALL fields locked
  'request_self_assessment': {
    '*': {
      alwaysLocked: true,
      reason: 'Resource management system workflow - all fields locked',
      allowAdvancedEdit: false,
    },
  },
  'validate_cost_assessment': {
    '*': {
      alwaysLocked: true,
      reason: 'Resource management system workflow - all fields locked',
      allowAdvancedEdit: false,
    },
  },
  'check_cost_patterns': {
    '*': {
      alwaysLocked: true,
      reason: 'Resource management system workflow - all fields locked',
      allowAdvancedEdit: false,
    },
  },
  'record_and_deduct_cost': {
    '*': {
      alwaysLocked: true,
      reason: 'Resource management system workflow - all fields locked',
      allowAdvancedEdit: false,
    },
  },
  'release_action_slot': {
    '*': {
      alwaysLocked: true,
      reason: 'Resource management system workflow - all fields locked',
      allowAdvancedEdit: false,
    },
  },
  
  // Workflow entry/exit points
  'workflow_input': {
    'input_schema': {
      alwaysLocked: true,
      reason: 'Defines workflow interface contract',
      allowAdvancedEdit: true,
    },
  },
  'workflow_output': {
    'output_key': {
      alwaysLocked: true,
      reason: 'Defines workflow output contract',
      allowAdvancedEdit: true,
    },
  },
  
  // Database operations - security risk
  'database_query': {
    'query': {
      alwaysLocked: true,
      reason: 'SQL queries in system workflows cannot be modified (security)',
      allowAdvancedEdit: false,
    },
  },
  
  // Transformations - workflow logic
  'json_transform': {
    'input_key': {
      alwaysLocked: true,
      reason: 'Data flow definition',
      allowAdvancedEdit: false,
    },
    'transform_expression': {
      alwaysLocked: true,
      reason: 'Transform logic is part of workflow design',
      allowAdvancedEdit: true,
    },
    'output_key': {
      alwaysLocked: true,
      reason: 'Other nodes depend on this output key',
      allowAdvancedEdit: true,
    },
  },
  'text_process': {
    'input_key': {
      alwaysLocked: true,
      reason: 'Data flow definition',
      allowAdvancedEdit: false,
    },
    'output_key': {
      alwaysLocked: true,
      reason: 'Other nodes depend on this output key',
      allowAdvancedEdit: true,
    },
  },
  'data_merge': {
    'input_keys': {
      alwaysLocked: true,
      reason: 'Data flow definition',
      allowAdvancedEdit: false,
    },
    'output_key': {
      alwaysLocked: true,
      reason: 'Other nodes depend on this output key',
      allowAdvancedEdit: true,
    },
  },
  'template_render': {
    'template': {
      alwaysLocked: true,
      reason: 'Template logic is part of workflow design',
      allowAdvancedEdit: true,
    },
    'output_key': {
      alwaysLocked: true,
      reason: 'Other nodes depend on this output key',
      allowAdvancedEdit: true,
    },
  },
  
  // System operations
  'task_create': {
    '*': {
      alwaysLocked: true,
      reason: 'Task creation is system integration point',
      allowAdvancedEdit: false,
    },
  },
  'metrics': {
    '*': {
      alwaysLocked: true,
      reason: 'Metrics collection is part of system observability',
      allowAdvancedEdit: false,
    },
  },
};

/**
 * Detect if a value contains template variables
 */
export function containsTemplateVariable(value: any): boolean {
  if (typeof value !== 'string') return false;
  return /\{\{[^}]+\}\}/.test(value);
}

/**
 * Detect if a value contains complex template expressions
 */
export function containsComplexTemplate(value: any): boolean {
  if (typeof value !== 'string') return false;
  // Complex patterns: conditionals, operators, multiple variables
  return /\{\{.*(?:if|else|and|or|>|<|==|!=).*\}\}/.test(value);
}

/**
 * Get field locking configuration
 */
export function getFieldLockConfig(
  workflow: LangGraphWorkflow | null,
  nodeType: string,
  fieldKey: string,
  fieldValue: any,
  field: NodeConfigField
): FieldLockConfig {
  // If no workflow or not a system workflow, don't lock
  if (!workflow || !workflow.is_system) {
    return { isLocked: false };
  }
  
  // System workflow - apply locking rules
  
  // 1. Check node-specific rules
  const nodeRules = NODE_LOCKING_RULES[nodeType];
  if (nodeRules) {
    // Check for wildcard rule (all fields locked)
    const wildcardRule = nodeRules['*'];
    if (wildcardRule) {
      return {
        isLocked: true,
        reason: wildcardRule.reason,
        lockedValue: fieldValue,
        allowedInAdvancedMode: wildcardRule.allowAdvancedEdit,
      };
    }
    
    // Check for field-specific rule
    const fieldRule = nodeRules[fieldKey];
    if (fieldRule?.alwaysLocked) {
      return {
        isLocked: true,
        reason: fieldRule.reason,
        lockedValue: fieldValue,
        allowedInAdvancedMode: fieldRule.allowAdvancedEdit,
      };
    }
  }
  
  // 2. Check if field contains template variables
  if (containsTemplateVariable(fieldValue)) {
    const isComplex = containsComplexTemplate(fieldValue);
    return {
      isLocked: true,
      reason: isComplex 
        ? 'This field uses complex runtime template expressions'
        : 'This field uses runtime template variables',
      lockedValue: fieldValue,
      allowedInAdvancedMode: !isComplex,  // Simple templates might be editable in advanced mode
    };
  }
  
  // 3. Check output_key fields (other nodes depend on these)
  if (fieldKey === 'output_key') {
    return {
      isLocked: true,
      reason: 'Other nodes reference this output key',
      lockedValue: fieldValue,
      allowedInAdvancedMode: true,
    };
  }
  
  // 4. Check if field is required for agent_id templates
  if (fieldKey === 'agent_id' && containsTemplateVariable(fieldValue)) {
    return {
      isLocked: true,
      reason: 'Agent is determined dynamically at runtime',
      lockedValue: fieldValue,
      allowedInAdvancedMode: false,
    };
  }
  
  // 5. Lock collection_name if auto-generation is enabled
  if (fieldKey === 'collection_name' && nodeType === 'vector_upsert') {
    // Would need to check auto_generate_collection config
    // For now, assume it should be locked if it's a template or empty
    if (!fieldValue || containsTemplateVariable(fieldValue)) {
      return {
        isLocked: true,
        reason: 'Collection name is auto-generated',
        lockedValue: fieldValue,
        allowedInAdvancedMode: false,
      };
    }
  }
  
  // 6. Safe to edit (optional parameters, preferences, etc.)
  return { isLocked: false };
}

/**
 * Get a user-friendly label for why a field is locked
 */
export function getLockReasonLabel(reason: string): string {
  const reasonMap: Record<string, string> = {
    'runtime template': '🔒 Runtime Variable',
    'system workflow': '🔒 System Workflow',
    'data flow': '🔒 Data Flow',
    'security': '🔒 Security',
    'workflow design': '🔒 Workflow Logic',
  };
  
  for (const [key, label] of Object.entries(reasonMap)) {
    if (reason.toLowerCase().includes(key)) {
      return label;
    }
  }
  
  return '🔒 Locked';
}

/**
 * Check if ANY field in a node is locked
 */
export function hasLockedFields(
  workflow: LangGraphWorkflow | null,
  nodeType: string,
  nodeConfig: Record<string, any>,
  configSchema: Record<string, NodeConfigField>
): boolean {
  if (!workflow || !workflow.is_system) {
    return false;
  }
  
  for (const [fieldKey, field] of Object.entries(configSchema)) {
    const fieldValue = nodeConfig[fieldKey];
    const lockConfig = getFieldLockConfig(workflow, nodeType, fieldKey, fieldValue, field);
    if (lockConfig.isLocked) {
      return true;
    }
  }
  
  return false;
}

/**
 * Get count of locked fields in a node
 */
export function getLockedFieldCount(
  workflow: LangGraphWorkflow | null,
  nodeType: string,
  nodeConfig: Record<string, any>,
  configSchema: Record<string, NodeConfigField>
): number {
  if (!workflow || !workflow.is_system) {
    return 0;
  }
  
  let count = 0;
  for (const [fieldKey, field] of Object.entries(configSchema)) {
    const fieldValue = nodeConfig[fieldKey];
    const lockConfig = getFieldLockConfig(workflow, nodeType, fieldKey, fieldValue, field);
    if (lockConfig.isLocked) {
      count++;
    }
  }
  
  return count;
}

