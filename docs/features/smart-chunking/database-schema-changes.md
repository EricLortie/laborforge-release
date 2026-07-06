# Database Schema Changes for Smart Chunking System

## Overview

This document outlines the database schema approach for the Configurable Smart Chunking System. **Phase 1 requires NO database schema changes** - the enhanced chunking system leverages existing infrastructure and JSON fields.

## Key Design Principles

### 1. **Leverage Existing Infrastructure**
- Use existing `ecosystems.settings` JSON field for chunking configuration
- Use existing `ecosystem_vector_providers.chunk_size` and `chunk_overlap` fields
- Use existing `ecosystem_document_chunks.chunk_metadata` JSON field for strategy tracking

### 2. **No Database Schema Changes**
- Phase 1 enhances existing functionality without schema modifications
- All chunking configuration stored in existing JSON fields
- Strategy metadata tracked in existing metadata fields

### 3. **Drop-in Enhancement**
- Smart chunking system works with current database schema
- No migration scripts or schema updates required
- Seamless integration with existing RAG pipeline

## Current Schema Analysis

### **Existing Fields That Support Smart Chunking**

#### 1. **`ecosystems` Table**
```sql
-- Existing fields that support chunking configuration
settings = Column(JSON, default={}, nullable=True)  -- Ecosystem-specific settings
default_chunk_size = Column(Integer, default=1000)  -- Current chunk size default
default_chunk_overlap = Column(Integer, default=200)  -- Current chunk overlap default
```

**Usage**: The `settings` JSON field will contain enhanced chunking configuration:
```json
{
  "chunking_config": {
    "default_strategy": "smart",
    "auto_select_strategy": true,
    "strategies": {
      "smart": {"enabled": true, "fallback_strategy": "fixed_size"},
      "code_aware": {"enabled": true, "preserve_functions": true},
      "table_aware": {"enabled": true, "preserve_table_structure": true}
    }
  }
}
```

#### 2. **`ecosystem_vector_providers` Table**
```sql
-- Existing fields that support chunking configuration
chunk_size = Column(Integer, server_default='1000')  -- Provider-specific chunk size
chunk_overlap = Column(Integer, server_default='200')  -- Provider-specific chunk overlap
```

**Usage**: These fields provide provider-level overrides for chunking parameters.

#### 3. **`ecosystem_documents` Table**
```sql
-- Existing fields that support chunking metadata
chunk_metadata = Column(JSON, default={})  -- Document-level chunking metadata
```

**Usage**: Store document-specific chunking strategy and parameters:
```json
{
  "chunking_strategy": "code_aware",
  "chunking_parameters": {"preserve_functions": true, "min_code_block_size": 100},
  "chunking_metadata": {"content_type": "code", "language": "python"}
}
```

#### 4. **`ecosystem_document_chunks` Table**
```sql
-- Existing fields that support chunking tracking
chunk_metadata = Column(JSON, default={})  -- Chunk-level metadata
chunk_type = Column(String(20), default='text')  -- Chunk type classification
```

**Usage**: Track chunking strategy and parameters used for each chunk:
```json
{
  "chunking_strategy_used": "code_aware",
  "chunking_parameters_used": {"preserve_functions": true},
  "chunk_metadata": {"function_boundaries": true, "code_language": "python"}
}
```

## Configuration Storage Strategy

### **1. Ecosystem-Level Configuration**
**Location**: `ecosystems.settings["chunking_config"]`

**Purpose**: Global chunking defaults and strategy configurations for the ecosystem.

**Structure**:
```json
{
  "chunking_config": {
    "default_strategy": "smart",
    "auto_select_strategy": true,
    "strategies": {
      "smart": {
        "enabled": true,
        "fallback_strategy": "fixed_size",
        "content_analysis": true
      },
      "fixed_size": {
        "enabled": true,
        "default_chunk_size": 1200,
        "default_chunk_overlap": 250
      },
      "code_aware": {
        "enabled": true,
        "preserve_functions": true,
        "preserve_classes": true,
        "min_code_block_size": 100
      },
      "table_aware": {
        "enabled": true,
        "preserve_table_structure": true,
        "max_table_chunk_size": 2000
      }
    }
  }
}
```

### **2. Provider-Level Overrides**
**Location**: `ecosystem_vector_providers.chunk_size` and `chunk_overlap`

**Purpose**: Provider-specific chunking parameter overrides.

**Usage**: These existing fields provide immediate overrides for chunk size and overlap.

### **3. Document-Level Configuration**
**Location**: `ecosystem_documents.chunk_metadata`

**Purpose**: Document-specific chunking strategy and parameters.

**Structure**:
```json
{
  "chunking_strategy": "code_aware",
  "chunking_parameters": {
    "preserve_functions": true,
    "min_code_block_size": 100
  },
  "chunking_metadata": {
    "content_type": "code",
    "language": "python",
    "complexity": "intermediate"
  }
}
```

### **4. Chunk-Level Tracking**
**Location**: `ecosystem_document_chunks.chunk_metadata`

**Purpose**: Track what strategy and parameters were used for each chunk.

**Structure**:
```json
{
  "chunking_strategy_used": "code_aware",
  "chunking_parameters_used": {
    "preserve_functions": true,
    "min_code_block_size": 100
  },
  "chunk_metadata": {
    "function_boundaries": true,
    "code_language": "python",
    "chunk_quality_score": 0.95
  }
}
```

## Configuration Inheritance

### **Cascading Configuration Flow**
The enhanced chunking system follows the existing cascading configuration pattern:

1. **System Ecosystem (ID: 1)**: Global defaults for all ecosystems
2. **Ecosystem Level**: Override defaults in `ecosystems.settings["chunking_config"]`
3. **Provider Level**: Override ecosystem settings in `ecosystem_vector_providers.chunk_size`/`chunk_overlap`
4. **Document Level**: Override provider settings in `ecosystem_documents.chunk_metadata`
5. **Chunk Level**: Track actual strategy used in `ecosystem_document_chunks.chunk_metadata`

### **Configuration Resolution**
```python
def get_chunking_config(self, ecosystem_id: int, provider_id: Optional[int] = None) -> Dict[str, Any]:
    """Get comprehensive chunking configuration using existing cascading system"""
    # 1. Check ecosystem-specific chunking config in ecosystems.settings
    ecosystem_settings = self.get_all_settings_for_ecosystem(ecosystem_id)
    chunking_config = ecosystem_settings.get("chunking_config", {})
    
    # 2. Check system ecosystem (id=1) for defaults
    if ecosystem_id != 1:
        system_settings = self.get_all_settings_for_ecosystem(1)
        system_chunking = system_settings.get("chunking_config", {})
        chunking_config = self._merge_chunking_configs(system_chunking, chunking_config)
    
    # 3. Check provider-specific overrides if provider_id provided
    if provider_id:
        provider_config = self.get_provider_config(ecosystem_id, "vector")
        if provider_config and "chunking_overrides" in provider_config:
            chunking_config = self._merge_chunking_configs(chunking_config, provider_config["chunking_overrides"])
    
    return chunking_config
```

## Data Seeding

### **Default Configuration Setup**
Since no database schema changes are needed, configuration is set up through application logic:

```python
def seed_default_chunking_config(ecosystem_id: int, db_session):
    """Seed default chunking configuration for a new ecosystem"""
    ecosystem = db_session.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
    if not ecosystem:
        return
    
    # Get or initialize settings
    if not ecosystem.settings:
        ecosystem.settings = {}
    
    # Set default chunking configuration
    ecosystem.settings["chunking_config"] = {
        "default_strategy": "smart",
        "auto_select_strategy": True,
        "strategies": {
            "smart": {
                "enabled": True,
                "fallback_strategy": "fixed_size",
                "content_analysis": True
            },
            "fixed_size": {
                "enabled": True,
                "default_chunk_size": 1000,
                "default_chunk_overlap": 200
            },
            "code_aware": {
                "enabled": True,
                "preserve_functions": True,
                "preserve_classes": True,
                "min_code_block_size": 100
            },
            "table_aware": {
                "enabled": True,
                "preserve_table_structure": True,
                "max_table_chunk_size": 2000
            }
        }
    }
    
    db_session.commit()
```

## Performance Considerations

### **1. JSON Field Indexing**
The existing JSON fields support efficient querying:

```sql
-- Example: Find documents using specific chunking strategy
SELECT * FROM ecosystem_documents 
WHERE chunk_metadata->>'chunking_strategy' = 'code_aware';

-- Example: Find chunks with specific strategy
SELECT * FROM ecosystem_document_chunks 
WHERE chunk_metadata->>'chunking_strategy_used' = 'code_aware';
```

### **2. Configuration Caching**
Configuration can be cached at the ecosystem level to avoid repeated JSON parsing:

```python
class ChunkingConfigCache:
    def __init__(self):
        self._cache = {}
        self._cache_ttl = 300  # 5 minutes
    
    def get_config(self, ecosystem_id: int) -> Dict[str, Any]:
        # Check cache first
        if ecosystem_id in self._cache:
            cached_time, cached_config = self._cache[ecosystem_id]
            if time.time() - cached_time < self._cache_ttl:
                return cached_config
        
        # Fetch from database and cache
        config = self._fetch_config_from_db(ecosystem_id)
        self._cache[ecosystem_id] = (time.time(), config)
        return config
```

## Migration Strategy

### **Phase 1: No Migration Required**
- **Status**: No database schema changes needed
- **Approach**: Leverage existing infrastructure
- **Timeline**: Immediate implementation possible

### **Future Phases: Optional Enhancements**
If additional fields are needed in future phases, they can be added through:

1. **New migration files** for additional tables or columns
2. **JSON field extensions** for additional configuration options
3. **Separate configuration tables** for complex strategy configurations

## Success Criteria

### **Phase 1 Database Requirements:**
- [ ] **No database schema changes** - existing infrastructure leveraged
- [ ] **Configuration storage** working in existing JSON fields
- [ ] **Configuration inheritance** following existing cascading pattern
- [ ] **Performance** maintained with existing indexing
- [ ] **Data integrity** preserved with existing constraints

## Conclusion

The smart chunking system achieves its goals **without requiring any database schema changes** in Phase 1. By leveraging existing infrastructure:

1. **Faster Implementation**: No migration scripts or schema updates needed
2. **Lower Risk**: Uses proven, tested database structure
3. **Better Performance**: Leverages existing indexes and constraints
4. **Easier Maintenance**: No additional database complexity

The system demonstrates that sophisticated functionality can be achieved through intelligent use of existing infrastructure rather than complex schema modifications. 