# Ontology System

## Knowledge Graph and Vocabulary Management

**Version**: 1.0.0
**Last Updated**: March 2026

---

## Overview

The ontology system provides a structured knowledge graph for each ecosystem. It enables agents to build, query, and evolve domain knowledge through entities, relationships, and controlled vocabulary.

**Key Principle**: Knowledge is versioned and bi-temporal. Schemas evolve through agent proposals with human approval.

---

## Core Concepts

### Ontology Version

Each ecosystem has versioned ontology schemas that define:
- **Entity Types**: Categories of things (Person, Organization, Concept, etc.)
- **Relationship Types**: How entities connect (works_for, related_to, etc.)
- **Terminology**: Domain-specific vocabulary rules
- **Business Rules**: Validation and inference rules

```python
# Schema evolution
version = OntologyVersion(
    ecosystem_id=1,
    version=3,
    entity_types=["Person", "Organization", "Project", "Skill"],
    relationship_types=["works_for", "manages", "contributes_to"],
    terminology={"preferred_terms": {"AI": "artificial intelligence"}},
    business_rules={"Person": {"requires": ["name"]}}
)
```

### Bi-Temporal Model

Entities and relationships track two time dimensions:

| Dimension | Fields | Purpose |
|-----------|--------|---------|
| **Valid Time** | `valid_from`, `valid_to` | When the fact was true in reality |
| **Transaction Time** | `recorded_at` | When the fact was recorded in the system |

This enables:
- Historical queries ("Who was CEO in 2024?")
- Audit trails ("When did we learn this?")
- Corrections without losing history

---

## Data Model

### OntologyEntity

Knowledge graph nodes representing things in the domain.

| Field | Type | Description |
|-------|------|-------------|
| `id` | int | Primary key |
| `ecosystem_id` | int | Owning ecosystem |
| `entity_type` | string | Type from ontology schema |
| `name` | string | Human-readable label |
| `canonical_name` | string | Normalized form for matching |
| `description` | text | Detailed description |
| `aliases` | json[] | Alternative names |
| `properties` | json | Arbitrary key-value data |
| `embedding` | vector | Semantic embedding for search |
| `confidence` | float | Extraction confidence (0-1) |
| `valid_from` | datetime | When fact became true |
| `valid_to` | datetime | When fact ceased to be true |
| `recorded_at` | datetime | When recorded in system |
| `source_type` | string | Origin: extraction, manual, import |
| `source_id` | string | Reference to source |

**Entity Type Categories**:
- Core: Person, Organization, Location, Event, Concept
- Technical: System, API, Database, Service, Component
- Business: Project, Product, Department, Role, Process
- Content: Document, Topic, Category, Tag

Entity types are extensible via schema proposals.

### OntologyRelationship

Edges connecting entities in the knowledge graph.

| Field | Type | Description |
|-------|------|-------------|
| `id` | int | Primary key |
| `ecosystem_id` | int | Owning ecosystem |
| `source_entity_id` | int | From entity |
| `target_entity_id` | int | To entity |
| `relationship_type` | string | Type from ontology schema |
| `properties` | json | Relationship attributes |
| `confidence` | float | Extraction confidence |
| `valid_from` | datetime | When relationship started |
| `valid_to` | datetime | When relationship ended |
| `recorded_at` | datetime | When recorded |
| `source_type` | string | Origin of relationship |
| `source_id` | string | Reference to source |

**Relationship Type Categories**:
- Organizational: works_for, manages, reports_to, member_of
- Technical: depends_on, implements, calls, extends
- Temporal: preceded_by, followed_by, concurrent_with
- Semantic: related_to, similar_to, opposite_of, part_of

Relationship types are extensible via schema proposals.

### GlossaryTerm

Controlled vocabulary with cascading resolution.

| Field | Type | Description |
|-------|------|-------------|
| `id` | int | Primary key |
| `ecosystem_id` | int | Scope (null = platform-wide) |
| `term` | string | The vocabulary term |
| `canonical_form` | string | Normalized form |
| `definition` | text | Meaning and usage |
| `abbreviation` | string | Short form (optional) |
| `synonyms` | json[] | Alternative terms |
| `related_terms` | json[] | Associated vocabulary |
| `domain` | string | Subject area |
| `usage_notes` | text | Context and examples |
| `source` | string | Origin reference |

**Cascading Resolution**:
1. Ecosystem-specific definition (ecosystem_id = X)
2. Platform-wide definition (ecosystem_id = null)
3. Default/undefined

### OntologySchemaProposal

Agent-initiated schema evolution with approval workflow.

| Field | Type | Description |
|-------|------|-------------|
| `id` | int | Primary key |
| `ecosystem_id` | int | Target ecosystem |
| `proposer_agent_id` | int | Agent making proposal |
| `proposal_type` | enum | entity_type, relationship_type, rule |
| `proposed_changes` | json | The proposed modifications |
| `justification` | text | Rationale for change |
| `status` | enum | pending, approved, rejected, withdrawn |
| `reviewed_by` | int | Approving user/agent |
| `review_notes` | text | Feedback on proposal |
| `reviewed_at` | datetime | Review timestamp |

**Proposal Workflow**:
```
Agent Proposes → Pending Review → Human/Admin Approves → Schema Updated
                              ↓
                         Rejected with Notes → Agent Revises
```

### OntologyExtractionLog

Audit trail for extraction operations.

| Field | Type | Description |
|-------|------|-------------|
| `id` | int | Primary key |
| `ecosystem_id` | int | Owning ecosystem |
| `source_type` | string | document, conversation, etc. |
| `source_id` | string | Reference to source |
| `extraction_type` | string | entities, relationships, both |
| `entities_extracted` | int | Count of entities |
| `relationships_extracted` | int | Count of relationships |
| `model_used` | string | LLM model for extraction |
| `processing_time_ms` | int | Duration |
| `error_message` | text | If extraction failed |

---

## MCP Tools

The `ontology` MCP server provides tools for knowledge graph operations.

### Entity Operations

| Tool | Capability | Description |
|------|------------|-------------|
| `create_entity` | `ontology.create` | Add new entity |
| `search_ontology` | `ontology.search` | Search entities |
| `get_entity` | `ontology.read` | Get entity details |
| `update_entity` | `ontology.update` | Modify entity |
| `delete_entity` | `ontology.delete` | Remove entity |
| `get_entity_relationships` | `ontology.read` | Get connected entities |

### Relationship Operations

| Tool | Capability | Description |
|------|------------|-------------|
| `add_relationship` | `ontology.update` | Create edge |
| `remove_relationship` | `ontology.delete` | Delete edge |
| `traverse_graph` | `ontology.read` | Navigate connections |

### Vocabulary Operations

| Tool | Capability | Description |
|------|------------|-------------|
| `lookup_glossary_term` | `ontology.glossary` | Get term definition |
| `define_term` | `ontology.glossary` | Add/update term |
| `list_domain_terms` | `ontology.glossary` | List by domain |

### Schema Operations

| Tool | Capability | Description |
|------|------------|-------------|
| `propose_entity_type` | `ontology.propose_schema` | Propose new type |
| `propose_relationship_type` | `ontology.propose_schema` | Propose new edge type |
| `review_schema_proposal` | `ontology.review_schema` | Approve/reject proposal |
| `get_ontology_schema` | `ontology.read` | Get current schema |

---

## Usage Patterns

### Entity Extraction from Documents

```python
# Automatic extraction during document processing
async def extract_entities(content: str, ecosystem_id: int):
    service = OntologyService(db, ecosystem_id)

    # LLM-based extraction
    entities = await service.extract_entities(
        content=content,
        entity_types=["Person", "Organization", "Concept"],
        confidence_threshold=0.7
    )

    # Store with provenance
    for entity in entities:
        await service.create_entity(
            entity_type=entity.type,
            name=entity.name,
            properties=entity.properties,
            source_type="extraction",
            source_id=document_id,
            confidence=entity.confidence
        )
```

### Temporal Queries

```python
# Historical state query
def get_org_structure_at(date: datetime, ecosystem_id: int):
    return db.query(OntologyEntity).join(
        OntologyRelationship,
        OntologyRelationship.source_entity_id == OntologyEntity.id
    ).filter(
        OntologyEntity.entity_type == "Person",
        OntologyRelationship.relationship_type == "works_for",
        OntologyEntity.valid_from <= date,
        or_(OntologyEntity.valid_to.is_(None), OntologyEntity.valid_to > date),
        OntologyRelationship.valid_from <= date,
        or_(OntologyRelationship.valid_to.is_(None), OntologyRelationship.valid_to > date)
    ).all()
```

### Schema Evolution

```python
# Agent proposes new entity type
async def propose_schema_extension(agent_id: int, ecosystem_id: int):
    proposal = OntologySchemaProposal(
        ecosystem_id=ecosystem_id,
        proposer_agent_id=agent_id,
        proposal_type="entity_type",
        proposed_changes={
            "name": "Milestone",
            "parent_type": "Event",
            "required_properties": ["name", "target_date"],
            "optional_properties": ["description", "status"]
        },
        justification="Need to track project milestones with dates"
    )
    db.add(proposal)
    # Triggers notification to admin for review
```

---

## Key Services

| Service | Location | Purpose |
|---------|----------|---------|
| `OntologyService` | `services/ontology_service.py` | Core CRUD operations |
| `OntologyExtractionService` | `services/ontology_extraction_service.py` | LLM-based extraction |
| `GlossaryService` | `services/glossary_service.py` | Vocabulary management |
| `OntologySchemaService` | `services/ontology_schema_service.py` | Schema evolution |

---

## API Endpoints

| Endpoint | Method | Description |
|----------|--------|-------------|
| `/api/ontology/entities` | GET | List entities (paginated) |
| `/api/ontology/entities` | POST | Create entity |
| `/api/ontology/entities/{id}` | GET | Get entity |
| `/api/ontology/entities/{id}` | PUT | Update entity |
| `/api/ontology/entities/{id}` | DELETE | Delete entity |
| `/api/ontology/relationships` | GET | List relationships |
| `/api/ontology/relationships` | POST | Create relationship |
| `/api/ontology/search` | POST | Semantic search |
| `/api/ontology/graph` | GET | Get subgraph |
| `/api/glossary/terms` | GET | List terms |
| `/api/glossary/terms/{term}` | GET | Lookup term |
| `/api/ontology/schema` | GET | Get current schema |
| `/api/ontology/schema/proposals` | GET/POST | Schema proposals |

---

## Integration Points

### RAG Integration

Ontology entities enhance RAG search:
- Entity embeddings enable semantic entity search
- Relationships provide context expansion
- Glossary terms normalize query vocabulary

### Conversation Context

Agents can query the knowledge graph during conversations:
```
User: "Who manages the AI project?"
Agent: [queries ontology for Person→manages→Project where Project.name="AI"]
Agent: "Sarah Chen manages the AI project. She's been in that role since January 2025."
```

### Document Processing

Content files trigger automatic extraction:
1. Document uploaded → RAG vectorization
2. Parallel: Entity extraction from content
3. Entities linked to document via source_id
4. Relationships inferred from co-occurrence

---

## Configuration

### Extraction Settings

```yaml
# Ecosystem settings
ontology:
  auto_extract: true
  extraction_confidence_threshold: 0.7
  default_entity_types:
    - Person
    - Organization
    - Concept
  max_entities_per_document: 100
  relationship_inference: true
```

### Schema Governance

```yaml
# Schema proposal settings
schema_governance:
  require_approval: true
  auto_approve_threshold: 0.95  # High-confidence proposals
  notify_admins: true
  proposal_expiry_days: 30
```

---

## See Also

- `CONTENT_AND_RAG.md` - Document vectorization and search
- `CAPABILITY_TAXONOMY.md` - Ontology capability definitions
- `CONVERSATIONS_AND_MEMORY.md` - Agent memory integration
- `MCP_SERVER_INTEGRATION.md` - Tool architecture

