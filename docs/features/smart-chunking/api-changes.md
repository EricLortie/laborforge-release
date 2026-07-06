# API Changes for Configurable Smart Chunking

## Overview

This document outlines the specific API changes required to implement the Configurable Smart Chunking System. These changes will add new endpoints for chunking configuration management and update existing endpoints to support chunking strategy selection.

## New API Endpoints

### 1. Chunking Strategies Endpoint

**Endpoint**: `GET /api/chunking-strategies`

**Purpose**: Retrieve available chunking strategies and their configuration parameters.

**Response Schema**:
```typescript
interface ChunkingStrategiesResponse {
  strategies: {
    [strategyName: string]: {
      display_name: string;
      description: string;
      parameters: {
        [paramName: string]: {
          type: 'number' | 'boolean' | 'string' | 'select';
          default: any;
          required: boolean;
          description: string;
          options?: string[]; // For select types
          min?: number; // For number types
          max?: number; // For number types
        };
      };
      use_cases: string[];
      performance_characteristics: {
        speed: 'fast' | 'medium' | 'slow';
        memory_usage: 'low' | 'medium' | 'high';
        quality: 'low' | 'medium' | 'high';
      };
    };
  };
  default_strategy: string;
  smart_selection_enabled: boolean;
}
```

**Example Response**:
```json
{
  "strategies": {
    "smart": {
      "display_name": "Smart Chunking",
      "description": "Automatically selects the best chunking strategy based on content analysis",
      "parameters": {},
      "use_cases": ["All document types", "Mixed content", "Optimal performance"],
      "performance_characteristics": {
        "speed": "medium",
        "memory_usage": "medium",
        "quality": "high"
      }
    },
    "fixed_size": {
      "display_name": "Fixed Size Chunking",
      "description": "Traditional token-based chunking with configurable size and overlap",
      "parameters": {
        "chunk_size": {
          "type": "number",
          "default": 1200,
          "required": true,
          "description": "Number of tokens per chunk",
          "min": 100,
          "max": 10000
        },
        "chunk_overlap": {
          "type": "number",
          "default": 250,
          "required": true,
          "description": "Number of overlapping tokens between chunks",
          "min": 0,
          "max": 1000
        }
      },
      "use_cases": ["Uniform text documents", "Simple content", "Predictable results"],
      "performance_characteristics": {
        "speed": "fast",
        "memory_usage": "low",
        "quality": "medium"
      }
    },
    "semantic": {
      "display_name": "Semantic Chunking",
      "description": "Content-aware chunking that preserves meaning and context",
      "parameters": {
        "chunk_size": {
          "type": "number",
          "default": 1000,
          "required": true,
          "description": "Target chunk size in tokens",
          "min": 500,
          "max": 2000
        },
        "chunk_overlap": {
          "type": "number",
          "default": 200,
          "required": true,
          "description": "Overlap between chunks",
          "min": 50,
          "max": 500
        },
        "semantic_threshold": {
          "type": "number",
          "default": 0.7,
          "required": false,
          "description": "Threshold for semantic boundary detection",
          "min": 0.1,
          "max": 1.0
        }
      },
      "use_cases": ["Narrative documents", "Technical content", "Meaning preservation"],
      "performance_characteristics": {
        "speed": "medium",
        "memory_usage": "medium",
        "quality": "high"
      }
    }
  },
  "default_strategy": "smart",
  "smart_selection_enabled": true
}
```

### 2. Ecosystem Chunking Configuration Endpoint

**Endpoint**: `GET /api/ecosystems/{ecosystem_id}/chunking-config`

**Purpose**: Retrieve chunking configuration for a specific ecosystem.

**Response Schema**:
```typescript
interface EcosystemChunkingConfigResponse {
  ecosystem_id: number;
  default_strategy: string;
  strategies: {
    [strategyName: string]: {
      enabled: boolean;
      parameters: {
        [paramName: string]: any;
      };
    };
  };
  smart_selection: {
    enabled: boolean;
    content_analysis: boolean;
    performance_tracking: boolean;
  };
  inherited_from?: {
    level: 'system' | 'ecosystem' | 'provider';
    source_id?: number;
    source_name?: string;
  };
}
```

**Example Response**:
```json
{
  "ecosystem_id": 1,
  "default_strategy": "smart",
  "strategies": {
    "fixed_size": {
      "enabled": true,
      "parameters": {
        "default_chunk_size": 1200,
        "default_chunk_overlap": 250
      }
    },
    "semantic": {
      "enabled": true,
      "parameters": {
        "default_chunk_size": 1000,
        "default_chunk_overlap": 200,
        "semantic_threshold": 0.7
      }
    },
    "paragraph": {
      "enabled": true,
      "parameters": {
        "max_paragraphs_per_chunk": 3,
        "min_paragraph_length": 100
      }
    }
  },
  "smart_selection": {
    "enabled": true,
    "content_analysis": true,
    "performance_tracking": true
  },
  "inherited_from": {
    "level": "ecosystem",
    "source_id": 1,
    "source_name": "Admin Ecosystem"
  }
}
```

### 3. Update Ecosystem Chunking Configuration Endpoint

**Endpoint**: `PUT /api/ecosystems/{ecosystem_id}/chunking-config`

**Purpose**: Update chunking configuration for a specific ecosystem.

**Request Schema**:
```typescript
interface UpdateEcosystemChunkingConfigRequest {
  default_strategy?: string;
  strategies?: {
    [strategyName: string]: {
      enabled?: boolean;
      parameters?: {
        [paramName: string]: any;
      };
    };
  };
  smart_selection?: {
    enabled?: boolean;
    content_analysis?: boolean;
    performance_tracking?: boolean;
  };
}
```

**Response Schema**:
```typescript
interface UpdateEcosystemChunkingConfigResponse {
  success: boolean;
  message: string;
  updated_config: EcosystemChunkingConfigResponse;
}
```

### 4. Vector Provider Chunking Configuration Endpoint

**Endpoint**: `GET /api/vector-providers/{provider_id}/chunking-config`

**Purpose**: Retrieve chunking configuration overrides for a specific vector provider.

**Response Schema**:
```typescript
interface VectorProviderChunkingConfigResponse {
  provider_id: number;
  provider_name: string;
  chunking_config: {
    strategy_overrides?: {
      [strategyName: string]: {
        [paramName: string]: any;
      };
    };
    enabled_strategies?: string[];
    performance_requirements?: {
      max_processing_time_ms?: number;
      memory_limit_mb?: number;
    };
  } | null;
  inherited_from: {
    level: 'system' | 'ecosystem' | 'provider';
    source_id?: number;
    source_name?: string;
  };
}
```

### 5. Update Vector Provider Chunking Configuration Endpoint

**Endpoint**: `PUT /api/vector-providers/{provider_id}/chunking-config`

**Purpose**: Update chunking configuration overrides for a specific vector provider.

**Request Schema**:
```typescript
interface UpdateVectorProviderChunkingConfigRequest {
  strategy_overrides?: {
    [strategyName: string]: {
      [paramName: string]: any;
    };
  };
  enabled_strategies?: string[];
  performance_requirements?: {
    max_processing_time_ms?: number;
    memory_limit_mb?: number;
  };
}
```

## Updated API Endpoints

### 1. Content Upload Endpoint

**Endpoint**: `POST /api/content/upload`

**Updated Request Schema**:
```typescript
interface ContentUploadRequest {
  file: File;
  agent_id?: number;
  chunking_override?: {
    strategy?: string;
    parameters?: {
      [paramName: string]: any;
    };
  };
}
```

**Updated Response Schema**:
```typescript
interface ContentUploadResponse {
  success: boolean;
  content_id: number;
  rag_task_id: string;
  chunking_info: {
    strategy_selected: string;
    parameters_used: {
      [paramName: string]: any;
    };
    selection_reason: string;
    confidence: number;
  };
  message: string;
}
```

### 2. Content List Endpoint

**Endpoint**: `GET /api/content`

**Updated Response Schema**:
```typescript
interface ContentItem {
  // ... existing fields ...
  chunking_metadata?: {
    strategy_used: string;
    parameters_used: {
      [paramName: string]: any;
    };
    content_analysis: {
      detected_type: string;
      language: string;
      has_tables: boolean;
      has_code: boolean;
      structure_complexity: string;
    };
    strategy_selection: {
      reason: string;
      confidence: number;
      alternatives_considered: string[];
    };
    chunking_results: {
      total_chunks: number;
      average_chunk_size: number;
      chunk_size_variance: number;
      quality_score: number;
    };
  };
}
```

### 3. Ecosystem Settings Endpoint

**Endpoint**: `PUT /api/ecosystems/{ecosystem_id}/settings`

**Updated Request Schema**:
```typescript
interface EcosystemSettingsUpdate {
  // ... existing fields ...
  chunking_config?: {
    default_strategy?: string;
    strategies?: {
      [strategyName: string]: {
        enabled?: boolean;
        parameters?: {
          [paramName: string]: any;
        };
      };
    };
    smart_selection?: {
      enabled?: boolean;
      content_analysis?: boolean;
      performance_tracking?: boolean;
    };
  };
}
```

## API Authentication and Authorization

### 1. Chunking Strategies Endpoint
- **Access**: Public (no authentication required)
- **Purpose**: Allow frontend to display available options

### 2. Ecosystem Configuration Endpoints
- **Access**: Ecosystem members, agents, or superusers
- **Validation**: User must belong to the specified ecosystem
- **Permissions**: 
  - Read: All ecosystem members
  - Write: Ecosystem admins and superusers

### 3. Vector Provider Configuration Endpoints
- **Access**: Superusers only
- **Purpose**: System-level configuration management

### 4. Content Upload with Chunking Override
- **Access**: Ecosystem members, agents, or superusers
- **Validation**: User must belong to the ecosystem
- **Override Limits**: Users can only override within ecosystem limits

## Error Handling

### 1. Validation Errors

**Invalid Strategy**:
```json
{
  "error": "validation_error",
  "message": "Invalid chunking strategy: 'invalid_strategy'",
  "details": {
    "field": "chunking_override.strategy",
    "allowed_values": ["smart", "fixed_size", "semantic", "paragraph", "code", "table"]
  }
}
```

**Invalid Parameters**:
```json
{
  "error": "validation_error",
  "message": "Invalid chunk size: 50000 (max: 10000)",
  "details": {
    "field": "chunking_override.parameters.chunk_size",
    "constraint": "max",
    "value": 50000,
    "limit": 10000
  }
}
```

### 2. Configuration Errors

**Strategy Not Enabled**:
```json
{
  "error": "configuration_error",
  "message": "Chunking strategy 'semantic' is not enabled for this ecosystem",
  "details": {
    "ecosystem_id": 1,
    "requested_strategy": "semantic",
    "enabled_strategies": ["fixed_size", "paragraph"]
  }
}
```

**Insufficient Permissions**:
```json
{
  "error": "permission_error",
  "message": "Insufficient permissions to update chunking configuration",
  "details": {
    "required_role": "admin",
    "user_role": "member"
  }
}
```

## Rate Limiting and Performance

### 1. Rate Limits
- **Configuration Updates**: 10 requests per minute per ecosystem
- **Strategy Information**: 100 requests per minute per user
- **Content Upload with Override**: 20 requests per minute per user

### 2. Performance Considerations
- **Caching**: Strategy definitions cached for 1 hour
- **Configuration**: Ecosystem configs cached for 15 minutes
- **Validation**: Client-side validation to reduce server load

## API Versioning

### 1. Current Version
- **Base Path**: `/api/v1/`
- **Chunking Endpoints**: New in v1.1

### 2. Backward Compatibility
- **Existing Endpoints**: Unchanged behavior
- **New Fields**: Optional in responses
- **Deprecation**: None planned

## Testing Strategy

### 1. Unit Tests
- **Parameter Validation**: All strategy parameters
- **Configuration Inheritance**: Proper fallback logic
- **Error Handling**: All error scenarios

### 2. Integration Tests
- **End-to-End Workflow**: Upload with chunking override
- **Configuration Updates**: Ecosystem and provider settings
- **Permission Validation**: Access control testing

### 3. Performance Tests
- **Response Times**: All new endpoints under 200ms
- **Memory Usage**: Efficient JSON handling
- **Database Queries**: Optimized configuration retrieval

## Documentation Updates

### 1. API Documentation
- **OpenAPI/Swagger**: Updated schemas
- **Examples**: Request/response samples
- **Error Codes**: Comprehensive error documentation

### 2. User Guides
- **Configuration**: How to set up chunking strategies
- **Overrides**: Using document-level overrides
- **Best Practices**: Strategy selection guidelines

### 3. Developer Documentation
- **Integration**: How to use chunking APIs
- **Customization**: Extending chunking strategies
- **Performance**: Optimization guidelines

## Next Steps

1. **Review API specifications** with development team
2. **Implement backend endpoints** following the roadmap
3. **Update frontend interfaces** to use new APIs
4. **Add comprehensive testing** for all endpoints
5. **Update API documentation** and user guides 