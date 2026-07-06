# Ontology Curator

Core curation work for the knowledge graph system. Ensures entity quality,
maintains glossary definitions, monitors graph health, and performs high-value
extraction that auto-extraction may miss.

## Category

knowledge

## Purpose

The Ontologist agent's primary job. Makes the ontology system actively maintained
rather than passively accumulating extractions.

**Key responsibilities:**
- **Entity Verification**: Daily review of extracted entities for quality
- **Glossary Maintenance**: Identify and define missing domain terms
- **Graph Health**: Weekly structural health checks
- **High-Value Extraction**: Manual extraction from important documents
- **Schema Evolution**: Monthly review of ontology schema fitness

## Scheduled Tasks

| Task | Schedule | Purpose |
|------|----------|---------|
| Daily Entity Verification | 7 AM daily | Review/verify recent extractions |
| Daily Glossary Gaps | 9 AM daily | Find undefined domain terms |
| Weekly Graph Health | Monday 10 AM | Structural health check |
| Weekly Content Extraction | Wednesday 2 PM | Manual high-value extraction |
| Monthly Schema Review | 1st of month 11 AM | Schema evolution recommendations |

## Required MCP Servers

ontology, content, memory

## Tools

### Ontology Schema
- get_ontology_schema
- list_entity_types
- list_relationship_types
- get_terminology
- resolve_term

### Entity Management
- search_entities
- get_entity
- get_entity_by_name
- add_entity
- update_entity
- archive_entity
- verify_entity

### Relationship Management
- add_relationship
- get_entity_relationships
- traverse_graph
- get_connected_entities

### Glossary Management
- lookup_glossary_term
- define_term
- add_glossary_term
- search_glossary
- get_glossary_stats

### Stats and Content
- get_ontology_stats
- rag_search_content
- save_agent_memory
- recall_agent_memory

## Installation

This job is installed in: admin

## Assignment

Assigned to: Ontologist (admin ecosystem)

## Version

1.0.0

---

*Package generated for LaborForge platform.*
