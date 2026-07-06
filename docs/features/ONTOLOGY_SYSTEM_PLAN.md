# Ontology System Development Plan

## Overview

A comprehensive knowledge graph and ontology system for LaborForge that enables ecosystems to define domain-specific schemas, extract entities from conversations/documents, and provide agents with structured knowledge access.

**Key Design Principles:**
- Per-ecosystem isolation with template inheritance
- Redis-cached for high performance
- Ecosystem-scoped MCP server (not admin server)
- Job system handles background extraction/maintenance
- Agents work with their own ecosystem's ontology

---

## Scalability and Extensibility Review (Phase 2.5)

### Design Principles Validated

The ontology system is designed for maximum scalability across diverse ecosystem types:

1. **Universal Base Template**: Contains primitives any ecosystem might need:
   - Person, Organization, Activity, Content, Location, Concept (original)
   - Event, Product, Service, Transaction, Metric (added for universality)

2. **Template Inheritance**: Child templates extend base without copying:
   - `extends: base` pulls in all universal entities
   - Child templates only define domain-specific additions
   - Deep merge combines parent + child properties intelligently

3. **Multi-Layer Customization**:
   ```
   Base Template → Domain Template → Ecosystem Customization
        ↓               ↓                    ↓
     Person          Client             Partner
     Activity        Project            Feature
   ```

### Available Domain Templates (9 total)

| Template | Domain | Key Entities |
|----------|--------|--------------|
| `base` | Universal | Person, Organization, Activity, Content, Location, Concept, Event, Product, Service, Transaction, Metric |
| `business` | B2B/Consulting | Client, Project, Deliverable, Meeting, Proposal, Contact |
| `creative` | Agencies/Studios | Artwork, Collection, Exhibition, Campaign, Asset |
| `community` | Social/Forums | Member, CommunityEvent, Discussion, Group, Resource, Achievement |
| `technical` | Software/Engineering | System, Feature, Bug, Component, Incident, API, Database |
| `healthcare` | Medical/Wellness | Patient, Provider, Facility, Appointment, Treatment, Medication |
| `education` | Learning/Schools | Student, Instructor, Course, Assignment, Program, Lesson |
| `retail` | E-commerce/Stores | Customer, StoreProduct, Order, Store, Promotion, Review, CartItem |
| `research` | Academic/Labs | Researcher, Publication, Grant, Experiment, Dataset, Lab |

### How to Add a New Ecosystem

1. **Choose a base template** that matches your domain
2. **Add custom entity types** in `ecosystem.yaml`:
   ```yaml
   ontology:
     enabled: true
     base_template: "business"  # or any template
     custom_entity_types:
       - name: MyCustomEntity
         extends: Activity  # extend any base or template entity
         properties:
           - { name: custom_field, type: string }
   ```

3. **Add custom relationships** if needed:
   ```yaml
   custom_relationship_types:
     - { name: my_relation, domain: Person, range: MyCustomEntity }
   ```

4. **Define terminology mappings**:
   ```yaml
   custom_terminology:
     user: member
     project: engagement
   ```

### How to Add a New Domain Template

1. Create template in `imports/system/ontology_templates.yaml`
2. Set `extends: base` (or chain from another template)
3. Define domain-specific entity_types that extend base types
4. Add domain-specific relationship_types
5. Define terminology mappings

No code changes required - the seeder automatically discovers new templates.

### Property Type System

Supported property types for maximum flexibility:
- **Primitives**: `string`, `text`, `integer`, `number`, `boolean`, `array`, `object`
- **Temporal**: `datetime`, `date`, `time`, `duration`
- **Enumerated**: `enum` (with `values` array)
- **Formatted**: `email`, `url`, `phone`
- **Financial**: `money` (with `currency`)
- **Measurement**: `percentage`, `coordinates`, `uuid`

### Scalability Characteristics

- **O(1) Template Resolution**: Templates are resolved at seed time, not runtime
- **Per-Ecosystem Isolation**: Each ecosystem has its own OntologyVersion record
- **Version Control**: Schema changes create new versions without breaking existing data
- **Lazy Entity Creation**: Entities are created during extraction, not at seed time
- **Redis Caching**: Service layer caches resolved schemas (Phase 3)

---

## Phase 1: Database Schema & Migrations

### 1.1 New Models

**File:** `modules/models.py`

```python
# ============================================================================
# ONTOLOGY SYSTEM MODELS
# ============================================================================

class OntologyVersion(Base):
    """
    Versioned ontology schema per ecosystem.
    Only one version can be active per ecosystem at a time.
    """
    __tablename__ = "ontology_versions"

    id = Column(Integer, primary_key=True)
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=False, index=True)
    version = Column(String(50), nullable=False)  # Semantic version "1.2.0"
    base_template = Column(String(100), nullable=True)  # "business", "creative", "community", null=custom

    # The ontology definition
    schema_json = Column(JSONB, nullable=False)
    # Schema structure:
    # {
    #   "entity_types": [...],
    #   "relationship_types": [...],
    #   "terminology": {...},
    #   "business_rules": [...]
    # }

    # Lifecycle
    is_active = Column(Boolean, default=False, index=True)
    is_draft = Column(Boolean, default=True)

    # Audit
    created_at = Column(DateTime, default=datetime.utcnow)
    created_by_user_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    created_by_agent_id = Column(Integer, ForeignKey("agents.id"), nullable=True)
    activated_at = Column(DateTime, nullable=True)

    # Relationships
    ecosystem = relationship("Ecosystem", back_populates="ontology_versions")
    entities = relationship("OntologyEntity", back_populates="ontology_version", cascade="all, delete-orphan")

    __table_args__ = (
        # Only one active version per ecosystem
        Index(
            'ix_ontology_version_active_unique',
            'ecosystem_id',
            unique=True,
            postgresql_where=text('is_active = true')
        ),
        # Fast lookup for active version
        Index('ix_ontology_version_ecosystem_active', 'ecosystem_id', 'is_active'),
    )


class OntologyEntity(Base):
    """
    Knowledge graph node conforming to ecosystem ontology.
    Represents extracted entities like People, Organizations, Projects, etc.
    """
    __tablename__ = "ontology_entities"

    id = Column(Integer, primary_key=True)
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=False, index=True)
    ontology_version_id = Column(Integer, ForeignKey("ontology_versions.id", ondelete="SET NULL"), nullable=True)

    # Entity identity
    entity_type = Column(String(100), nullable=False, index=True)  # "Client", "Project", etc.
    name = Column(String(500), nullable=False)
    canonical_name = Column(String(500), nullable=False, index=True)  # Lowercased, normalized for dedup
    description = Column(Text, nullable=True)

    # Flexible properties matching ontology schema
    properties = Column(JSONB, default=dict)
    # Example: {"industry": "technology", "contract_value": 50000}

    # Vector embedding for semantic search
    embedding = Column(Vector(1536), nullable=True)

    # Provenance tracking
    source_type = Column(String(50), nullable=False)  # "conversation", "document", "manual", "agent", "import"
    source_id = Column(String(200), nullable=True)  # Reference to source (conversation_id, document_id, etc.)
    source_context = Column(Text, nullable=True)  # The text that entity was extracted from
    extracted_by_agent_id = Column(Integer, ForeignKey("agents.id", ondelete="SET NULL"), nullable=True)

    # Confidence and validation
    confidence = Column(Float, default=1.0)  # 0.0-1.0, LLM extraction confidence
    is_verified = Column(Boolean, default=False)  # Human/admin verified
    verification_notes = Column(Text, nullable=True)

    # Bi-temporal model
    valid_from = Column(DateTime, default=datetime.utcnow)  # When this fact became true
    valid_to = Column(DateTime, nullable=True)  # When this fact stopped being true (NULL = still valid)
    recorded_at = Column(DateTime, default=datetime.utcnow)  # When we learned this

    # Lifecycle
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, onupdate=datetime.utcnow)
    archived_at = Column(DateTime, nullable=True)

    # Relationships
    ecosystem = relationship("Ecosystem", back_populates="ontology_entities")
    ontology_version = relationship("OntologyVersion", back_populates="entities")
    extracted_by_agent = relationship("Agent", foreign_keys=[extracted_by_agent_id])

    outgoing_relationships = relationship(
        "OntologyRelationship",
        foreign_keys="OntologyRelationship.source_entity_id",
        back_populates="source_entity",
        cascade="all, delete-orphan"
    )
    incoming_relationships = relationship(
        "OntologyRelationship",
        foreign_keys="OntologyRelationship.target_entity_id",
        back_populates="target_entity",
        cascade="all, delete-orphan"
    )

    __table_args__ = (
        # Fast entity lookup
        Index('ix_ontology_entity_lookup', 'ecosystem_id', 'entity_type', 'canonical_name'),
        # Embedding similarity search (requires pgvector)
        Index('ix_ontology_entity_embedding', 'embedding', postgresql_using='ivfflat'),
        # Active entities only
        Index('ix_ontology_entity_active', 'ecosystem_id', 'entity_type', postgresql_where=text('archived_at IS NULL')),
    )

    @property
    def is_active(self) -> bool:
        return self.archived_at is None and self.valid_to is None


class OntologyRelationship(Base):
    """
    Knowledge graph edge between entities.
    Represents typed relationships like "manages", "contracted_with", etc.
    """
    __tablename__ = "ontology_relationships"

    id = Column(Integer, primary_key=True)
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=False, index=True)

    # Relationship endpoints
    source_entity_id = Column(Integer, ForeignKey("ontology_entities.id", ondelete="CASCADE"), nullable=False, index=True)
    target_entity_id = Column(Integer, ForeignKey("ontology_entities.id", ondelete="CASCADE"), nullable=False, index=True)

    # Relationship type from ontology schema
    relationship_type = Column(String(100), nullable=False, index=True)  # "manages", "contracted_with"

    # Optional properties on the relationship
    properties = Column(JSONB, default=dict)
    # Example: {"start_date": "2024-01-01", "role": "lead"}

    # Provenance
    source_type = Column(String(50), nullable=False)  # "conversation", "document", "manual", "agent", "import"
    source_id = Column(String(200), nullable=True)
    extracted_by_agent_id = Column(Integer, ForeignKey("agents.id", ondelete="SET NULL"), nullable=True)

    # Confidence
    confidence = Column(Float, default=1.0)
    is_verified = Column(Boolean, default=False)

    # Temporal validity
    valid_from = Column(DateTime, default=datetime.utcnow)
    valid_to = Column(DateTime, nullable=True)
    recorded_at = Column(DateTime, default=datetime.utcnow)

    # Lifecycle
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, onupdate=datetime.utcnow)

    # Relationships
    ecosystem = relationship("Ecosystem")
    source_entity = relationship("OntologyEntity", foreign_keys=[source_entity_id], back_populates="outgoing_relationships")
    target_entity = relationship("OntologyEntity", foreign_keys=[target_entity_id], back_populates="incoming_relationships")
    extracted_by_agent = relationship("Agent", foreign_keys=[extracted_by_agent_id])

    __table_args__ = (
        # Fast relationship traversal
        Index('ix_ontology_rel_source', 'source_entity_id', 'relationship_type'),
        Index('ix_ontology_rel_target', 'target_entity_id', 'relationship_type'),
        Index('ix_ontology_rel_ecosystem_type', 'ecosystem_id', 'relationship_type'),
        # Prevent exact duplicates
        Index(
            'ix_ontology_rel_unique_active',
            'ecosystem_id', 'source_entity_id', 'target_entity_id', 'relationship_type',
            unique=True,
            postgresql_where=text('valid_to IS NULL')
        ),
    )


class OntologyExtractionLog(Base):
    """
    Audit log for ontology extraction operations.
    Tracks what was extracted, from where, by whom.
    """
    __tablename__ = "ontology_extraction_logs"

    id = Column(Integer, primary_key=True)
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=False, index=True)

    # What triggered extraction
    trigger_type = Column(String(50), nullable=False)  # "scheduled_job", "conversation", "manual", "document_upload"
    trigger_id = Column(String(200), nullable=True)  # job_id, conversation_id, etc.

    # Source analyzed
    source_type = Column(String(50), nullable=False)  # "conversation", "document", "text"
    source_id = Column(String(200), nullable=True)
    source_text_length = Column(Integer, nullable=True)

    # Agent that performed extraction
    agent_id = Column(Integer, ForeignKey("agents.id", ondelete="SET NULL"), nullable=True)

    # Results
    entities_found = Column(Integer, default=0)
    entities_created = Column(Integer, default=0)
    entities_updated = Column(Integer, default=0)
    entities_skipped = Column(Integer, default=0)  # Duplicates
    relationships_found = Column(Integer, default=0)
    relationships_created = Column(Integer, default=0)

    # Performance
    extraction_duration_ms = Column(Integer, nullable=True)
    llm_tokens_used = Column(Integer, nullable=True)

    # Status
    status = Column(String(50), default="pending")  # "pending", "running", "completed", "failed"
    error_message = Column(Text, nullable=True)

    # Timestamps
    started_at = Column(DateTime, default=datetime.utcnow)
    completed_at = Column(DateTime, nullable=True)

    __table_args__ = (
        Index('ix_ontology_extraction_ecosystem_time', 'ecosystem_id', 'started_at'),
    )
```

### 1.2 Migration

**File:** `alembic/versions/xxxx_add_ontology_system.py`

```bash
# Generate migration
docker exec laborforge-dev-api-1 alembic revision --autogenerate -m "add_ontology_system"
```

**Post-migration requirements:**
- Ensure pgvector extension is enabled (already exists for memory system)
- Create IVFFlat index after initial data population for performance

### 1.3 Model Registration

**File:** `modules/models.py` - Add to Ecosystem model:

```python
class Ecosystem(Base):
    # ... existing fields ...

    # Ontology relationships
    ontology_versions = relationship("OntologyVersion", back_populates="ecosystem", cascade="all, delete-orphan")
    ontology_entities = relationship("OntologyEntity", back_populates="ecosystem", cascade="all, delete-orphan")
```

---

## Phase 2: Imports & Seeding

### 2.1 Ontology Templates

**File:** `imports/system/ontology_templates.yaml`

```yaml
# Base ontology - all ecosystems inherit from this
templates:
  # ============================================================================
  # BASE TEMPLATE - Universal foundation
  # ============================================================================
  base:
    version: "1.0.0"
    description: "Foundation ontology inherited by all ecosystems"

    entity_types:
      - name: Person
        description: "An individual human"
        properties:
          - { name: name, type: string, required: true, description: "Full name" }
          - { name: email, type: string, format: email, description: "Email address" }
          - { name: role, type: string, description: "Primary role or title" }
          - { name: organization, type: string, description: "Primary organization affiliation" }

      - name: Organization
        description: "A company, institution, or group"
        properties:
          - { name: name, type: string, required: true }
          - { name: type, type: enum, values: [company, nonprofit, government, educational, other] }
          - { name: website, type: string, format: url }
          - { name: industry, type: string }
          - { name: size, type: enum, values: [startup, small, medium, large, enterprise] }

      - name: Activity
        description: "A project, task, event, or initiative"
        properties:
          - { name: name, type: string, required: true }
          - { name: description, type: text }
          - { name: status, type: enum, values: [planned, active, paused, completed, cancelled], default: planned }
          - { name: start_date, type: datetime }
          - { name: end_date, type: datetime }
          - { name: priority, type: enum, values: [low, medium, high, critical] }

      - name: Content
        description: "A document, article, file, or media"
        properties:
          - { name: title, type: string, required: true }
          - { name: type, type: enum, values: [document, article, report, presentation, media, other] }
          - { name: summary, type: text }
          - { name: created_date, type: datetime }
          - { name: url, type: string, format: url }

      - name: Location
        description: "A physical or virtual place"
        properties:
          - { name: name, type: string, required: true }
          - { name: type, type: enum, values: [physical, virtual, hybrid] }
          - { name: address, type: string }
          - { name: city, type: string }
          - { name: country, type: string }

      - name: Concept
        description: "An abstract idea, topic, or theme"
        properties:
          - { name: name, type: string, required: true }
          - { name: definition, type: text }
          - { name: domain, type: string, description: "Knowledge domain this concept belongs to" }

    relationship_types:
      # Person relationships
      - { name: works_for, domain: Person, range: Organization, description: "Employment relationship" }
      - { name: manages, domain: Person, range: Person, description: "Management relationship" }
      - { name: collaborates_with, domain: Person, range: Person, description: "Collaboration between people" }
      - { name: participates_in, domain: Person, range: Activity, description: "Participation in activity" }
      - { name: created, domain: Person, range: Content, description: "Authorship" }

      # Organization relationships
      - { name: partner_of, domain: Organization, range: Organization, description: "Partnership" }
      - { name: subsidiary_of, domain: Organization, range: Organization, description: "Ownership hierarchy" }
      - { name: located_at, domain: Organization, range: Location }

      # Activity relationships
      - { name: part_of, domain: Activity, range: Activity, description: "Activity hierarchy" }
      - { name: depends_on, domain: Activity, range: Activity, description: "Dependency" }
      - { name: produces, domain: Activity, range: Content, description: "Activity output" }

      # Content relationships
      - { name: references, domain: Content, range: Content, description: "Citation or reference" }
      - { name: about, domain: Content, range: Concept, description: "Topic relationship" }

      # Generic
      - { name: related_to, domain: "*", range: "*", description: "Generic relationship" }

    terminology: {}

    business_rules: []

  # ============================================================================
  # BUSINESS TEMPLATE - Professional services, B2B, consulting
  # ============================================================================
  business:
    version: "1.0.0"
    extends: base
    description: "Professional services, consulting, and B2B ecosystems"

    entity_types:
      - name: Client
        extends: Organization
        description: "A customer organization"
        properties:
          - { name: contract_value, type: number, description: "Total contract value" }
          - { name: contract_tier, type: enum, values: [starter, growth, professional, enterprise, premium] }
          - { name: account_manager, type: string }
          - { name: renewal_date, type: datetime }
          - { name: health_score, type: number, min: 0, max: 100 }

      - name: Project
        extends: Activity
        description: "A client engagement or internal project"
        properties:
          - { name: budget, type: number }
          - { name: billing_type, type: enum, values: [hourly, fixed, retainer, milestone] }
          - { name: utilization, type: number, min: 0, max: 100, description: "Percentage of budget used" }
          - { name: phase, type: enum, values: [discovery, planning, execution, delivery, maintenance] }

      - name: Deliverable
        extends: Content
        description: "A work product delivered to client"
        properties:
          - { name: due_date, type: datetime }
          - { name: approval_status, type: enum, values: [draft, internal_review, client_review, approved, rejected] }
          - { name: version, type: string }

      - name: Meeting
        extends: Activity
        description: "A scheduled meeting or call"
        properties:
          - { name: meeting_type, type: enum, values: [kickoff, status, review, planning, workshop, demo] }
          - { name: attendees_count, type: integer }
          - { name: action_items_count, type: integer }

      - name: Proposal
        extends: Content
        description: "A business proposal or quote"
        properties:
          - { name: value, type: number }
          - { name: status, type: enum, values: [draft, sent, negotiating, won, lost] }
          - { name: win_probability, type: number, min: 0, max: 100 }
          - { name: expected_close_date, type: datetime }

    relationship_types:
      - { name: contracted_with, domain: Client, range: Project, description: "Client-project relationship" }
      - { name: account_owns, domain: Person, range: Client, description: "Account ownership" }
      - { name: leads, domain: Person, range: Project, description: "Project leadership" }
      - { name: delivers, domain: Project, range: Deliverable, description: "Project deliverables" }
      - { name: scheduled_for, domain: Meeting, range: Project, description: "Meeting context" }
      - { name: proposed_to, domain: Proposal, range: Client, description: "Proposal target" }
      - { name: resulted_in, domain: Proposal, range: Project, description: "Won proposal" }

    terminology:
      customer: client
      account: client
      employee: team_member
      staff: team_member
      task: deliverable
      work: deliverable
      engagement: project
      gig: project
      contract: project
      job: project

    business_rules:
      - name: premium_client
        description: "Clients with contract value over $100k are premium tier"
        condition: "entity.type == 'Client' && entity.properties.contract_value > 100000"
        implication: "entity.properties.contract_tier = 'premium'"

      - name: at_risk_project
        description: "Projects with >80% utilization and incomplete status need attention"
        condition: "entity.type == 'Project' && entity.properties.utilization > 80 && entity.properties.status != 'completed'"
        implication: "flag_for_review"

  # ============================================================================
  # CREATIVE TEMPLATE - Agencies, studios, artists
  # ============================================================================
  creative:
    version: "1.0.0"
    extends: base
    description: "Creative agencies, studios, artists, and media companies"

    entity_types:
      - name: Artwork
        extends: Content
        description: "A creative work"
        properties:
          - { name: medium, type: enum, values: [digital, print, video, audio, mixed_media, installation, performance] }
          - { name: dimensions, type: string }
          - { name: edition, type: string }
          - { name: price, type: number }

      - name: Collection
        description: "A curated group of artworks"
        properties:
          - { name: name, type: string, required: true }
          - { name: theme, type: string }
          - { name: curator, type: string }
          - { name: works_count, type: integer }

      - name: Exhibition
        extends: Activity
        description: "A public showing of work"
        properties:
          - { name: venue, type: string }
          - { name: opening_date, type: datetime }
          - { name: closing_date, type: datetime }
          - { name: attendance, type: integer }

      - name: Campaign
        extends: Activity
        description: "A marketing or creative campaign"
        properties:
          - { name: brand, type: string }
          - { name: budget, type: number }
          - { name: reach, type: integer }
          - { name: engagement_rate, type: number }

      - name: Asset
        extends: Content
        description: "A creative asset (image, video, etc.)"
        properties:
          - { name: format, type: string }
          - { name: resolution, type: string }
          - { name: license, type: enum, values: [owned, licensed, royalty_free, rights_managed] }

    relationship_types:
      - { name: part_of_collection, domain: Artwork, range: Collection }
      - { name: exhibited_at, domain: Artwork, range: Exhibition }
      - { name: created_for, domain: Asset, range: Campaign }
      - { name: inspired_by, domain: Artwork, range: Artwork }
      - { name: commissioned_by, domain: Artwork, range: Organization }

    terminology:
      piece: artwork
      work: artwork
      show: exhibition
      gallery: exhibition
      project: campaign
      brief: campaign

  # ============================================================================
  # COMMUNITY TEMPLATE - Forums, social platforms, member organizations
  # ============================================================================
  community:
    version: "1.0.0"
    extends: base
    description: "Communities, forums, member organizations, and social platforms"

    entity_types:
      - name: Member
        extends: Person
        description: "A community member"
        properties:
          - { name: join_date, type: datetime }
          - { name: membership_level, type: enum, values: [free, basic, premium, vip, founder] }
          - { name: reputation_score, type: integer }
          - { name: contribution_count, type: integer }
          - { name: badges, type: array }

      - name: Event
        extends: Activity
        description: "A community event"
        properties:
          - { name: event_type, type: enum, values: [meetup, workshop, conference, webinar, social, hackathon] }
          - { name: location, type: string }
          - { name: capacity, type: integer }
          - { name: registered_count, type: integer }
          - { name: attended_count, type: integer }

      - name: Discussion
        extends: Content
        description: "A forum thread or discussion"
        properties:
          - { name: category, type: string }
          - { name: replies_count, type: integer }
          - { name: views_count, type: integer }
          - { name: is_pinned, type: boolean }
          - { name: is_resolved, type: boolean }

      - name: Group
        extends: Organization
        description: "A sub-community or interest group"
        properties:
          - { name: member_count, type: integer }
          - { name: visibility, type: enum, values: [public, private, secret] }
          - { name: focus, type: string }

      - name: Resource
        extends: Content
        description: "A shared community resource"
        properties:
          - { name: resource_type, type: enum, values: [guide, tutorial, template, tool, link] }
          - { name: difficulty, type: enum, values: [beginner, intermediate, advanced] }
          - { name: upvotes, type: integer }

    relationship_types:
      - { name: member_of, domain: Member, range: Group }
      - { name: moderates, domain: Member, range: Group }
      - { name: attends, domain: Member, range: Event }
      - { name: organized_by, domain: Event, range: Group }
      - { name: started, domain: Member, range: Discussion }
      - { name: replied_to, domain: Discussion, range: Discussion }
      - { name: contributed, domain: Member, range: Resource }
      - { name: endorses, domain: Member, range: Member }

    terminology:
      user: member
      participant: member
      attendee: member
      thread: discussion
      post: discussion
      topic: discussion
      channel: group
      category: group

  # ============================================================================
  # TECHNICAL TEMPLATE - Software, engineering, tech companies
  # ============================================================================
  technical:
    version: "1.0.0"
    extends: base
    description: "Software development, engineering, and technology ecosystems"

    entity_types:
      - name: System
        extends: Organization
        description: "A software system or application"
        properties:
          - { name: system_type, type: enum, values: [web_app, mobile_app, api, service, database, infrastructure] }
          - { name: tech_stack, type: array }
          - { name: status, type: enum, values: [development, staging, production, deprecated] }
          - { name: version, type: string }

      - name: Feature
        extends: Activity
        description: "A product feature or capability"
        properties:
          - { name: feature_type, type: enum, values: [enhancement, new, fix, refactor, infrastructure] }
          - { name: complexity, type: enum, values: [trivial, simple, medium, complex, epic] }
          - { name: story_points, type: integer }

      - name: Bug
        extends: Activity
        description: "A defect or issue"
        properties:
          - { name: severity, type: enum, values: [critical, high, medium, low, cosmetic] }
          - { name: environment, type: enum, values: [production, staging, development] }
          - { name: reproduction_steps, type: text }

      - name: Component
        description: "A software component or module"
        properties:
          - { name: name, type: string, required: true }
          - { name: type, type: enum, values: [frontend, backend, database, integration, library] }
          - { name: language, type: string }
          - { name: maintainer, type: string }

      - name: Incident
        extends: Activity
        description: "A production incident or outage"
        properties:
          - { name: severity, type: enum, values: [sev1, sev2, sev3, sev4] }
          - { name: impact, type: text }
          - { name: root_cause, type: text }
          - { name: resolution, type: text }
          - { name: duration_minutes, type: integer }

    relationship_types:
      - { name: depends_on, domain: System, range: System }
      - { name: contains, domain: System, range: Component }
      - { name: implements, domain: Feature, range: System }
      - { name: affects, domain: Bug, range: Component }
      - { name: caused_by, domain: Incident, range: Bug }
      - { name: owns, domain: Person, range: Component }
      - { name: assigned_to, domain: Feature, range: Person }
      - { name: reviewed_by, domain: Feature, range: Person }

    terminology:
      app: system
      application: system
      service: system
      repo: component
      repository: component
      module: component
      ticket: feature
      issue: bug
      story: feature
      task: feature
```

### 2.2 Per-Ecosystem Ontology Configuration

**File:** `imports/ecosystems/admin/ecosystem.yaml` - Add ontology section:

```yaml
# Add to settings section
settings:
  # ... existing settings ...

  ontology:
    enabled: true
    base_template: null  # Admin uses raw base
    auto_extract: false  # Admin doesn't auto-extract
    extraction_config:
      min_confidence: 0.7
      require_verification_above: 0.9
      max_entities_per_extraction: 50
```

**File:** `imports/ecosystems/laborforge/ecosystem.yaml`:

```yaml
settings:
  ontology:
    enabled: true
    base_template: "business"
    auto_extract: true

    # Custom entity types extending business template
    custom_entity_types:
      - name: Partner
        extends: Organization
        description: "A technology or service partner"
        properties:
          - { name: partnership_type, type: enum, values: [technology, service, referral, integration] }
          - { name: partnership_level, type: enum, values: [bronze, silver, gold, platinum] }

    # Custom relationships
    custom_relationship_types:
      - { name: integrates_with, domain: Partner, range: System, description: "Technology integration" }

    # Ecosystem-specific terminology
    custom_terminology:
      ecosystem: client
      workspace: project
      agent: team_member

    extraction_config:
      min_confidence: 0.75
      require_verification_above: 0.95
      max_entities_per_extraction: 100
      extract_from_conversations: true
      extract_from_documents: true
```

**File:** `imports/ecosystems/the-lofts/ecosystem.yaml`:

```yaml
settings:
  ontology:
    enabled: true
    base_template: "community"
    auto_extract: true

    custom_entity_types:
      - name: Room
        extends: Location
        description: "A social space in The Lofts"
        properties:
          - { name: room_type, type: enum, values: [public, private, community] }
          - { name: theme, type: string }
          - { name: host_agent, type: string }

    custom_relationship_types:
      - { name: hosts, domain: Person, range: Event }
      - { name: regular_at, domain: Member, range: Room }

    extraction_config:
      min_confidence: 0.6  # Lower threshold for social context
      extract_from_conversations: true
      extract_from_social_posts: true
```

### 2.3 Ontology Seeder

**File:** `modules/seed_ontology.py`

```python
"""
Ontology seeding module.
Seeds base templates and ecosystem-specific ontology versions.
"""

import logging
from pathlib import Path
from typing import Optional

import yaml
from sqlalchemy.orm import Session

from modules.models import Ecosystem, OntologyVersion
from modules.utils.deep_merge import deep_merge

logger = logging.getLogger(__name__)

TEMPLATES_PATH = Path("imports/system/ontology_templates.yaml")


def load_ontology_templates() -> dict:
    """Load base ontology templates from YAML."""
    if not TEMPLATES_PATH.exists():
        logger.warning(f"Ontology templates file not found: {TEMPLATES_PATH}")
        return {"templates": {}}

    with open(TEMPLATES_PATH) as f:
        return yaml.safe_load(f)


def resolve_template_inheritance(templates: dict, template_name: str) -> dict:
    """
    Resolve template inheritance chain.
    Returns fully merged template with all inherited properties.
    """
    if template_name not in templates:
        logger.warning(f"Template '{template_name}' not found, using base")
        template_name = "base"

    template = templates[template_name].copy()

    # Resolve inheritance
    if "extends" in template and template["extends"] in templates:
        parent = resolve_template_inheritance(templates, template["extends"])
        # Merge parent into template (template values override parent)
        template = deep_merge(parent, template)

    return template


def build_ecosystem_ontology(
    ecosystem: Ecosystem,
    templates: dict
) -> dict:
    """
    Build complete ontology for an ecosystem by merging:
    1. Base template (from ecosystem.settings.ontology.base_template)
    2. Custom entity types
    3. Custom relationship types
    4. Custom terminology
    """
    settings = ecosystem.settings or {}
    ontology_settings = settings.get("ontology", {})

    if not ontology_settings.get("enabled", False):
        return None

    # Start with base template
    base_template_name = ontology_settings.get("base_template", "base")
    if base_template_name:
        schema = resolve_template_inheritance(templates, base_template_name)
    else:
        schema = resolve_template_inheritance(templates, "base")

    # Merge custom entity types
    custom_entities = ontology_settings.get("custom_entity_types", [])
    if custom_entities:
        existing_names = {e["name"] for e in schema.get("entity_types", [])}
        for entity in custom_entities:
            if entity["name"] in existing_names:
                # Update existing
                for i, e in enumerate(schema["entity_types"]):
                    if e["name"] == entity["name"]:
                        schema["entity_types"][i] = deep_merge(e, entity)
                        break
            else:
                # Add new
                schema.setdefault("entity_types", []).append(entity)

    # Merge custom relationship types
    custom_rels = ontology_settings.get("custom_relationship_types", [])
    if custom_rels:
        existing_names = {r["name"] for r in schema.get("relationship_types", [])}
        for rel in custom_rels:
            if rel["name"] not in existing_names:
                schema.setdefault("relationship_types", []).append(rel)

    # Merge terminology
    custom_terminology = ontology_settings.get("custom_terminology", {})
    schema["terminology"] = {
        **schema.get("terminology", {}),
        **custom_terminology
    }

    # Add extraction config
    schema["extraction_config"] = ontology_settings.get("extraction_config", {
        "min_confidence": 0.7,
        "require_verification_above": 0.9,
        "max_entities_per_extraction": 50
    })

    return schema


def seed_ontology_versions(db: Session) -> None:
    """
    Seed ontology versions for all ecosystems with ontology enabled.
    """
    logger.info("Seeding ontology versions...")

    # Load templates
    template_data = load_ontology_templates()
    templates = template_data.get("templates", {})

    if not templates:
        logger.warning("No ontology templates found, skipping")
        return

    # Get all ecosystems
    ecosystems = db.query(Ecosystem).all()

    for ecosystem in ecosystems:
        settings = ecosystem.settings or {}
        ontology_settings = settings.get("ontology", {})

        if not ontology_settings.get("enabled", False):
            logger.debug(f"Ontology disabled for {ecosystem.slug}, skipping")
            continue

        # Check if active version already exists
        existing = db.query(OntologyVersion).filter(
            OntologyVersion.ecosystem_id == ecosystem.id,
            OntologyVersion.is_active == True
        ).first()

        if existing:
            logger.debug(f"Active ontology version exists for {ecosystem.slug}, skipping")
            continue

        # Build ontology schema
        schema = build_ecosystem_ontology(ecosystem, templates)
        if not schema:
            continue

        # Create version
        version = OntologyVersion(
            ecosystem_id=ecosystem.id,
            version="1.0.0",
            base_template=ontology_settings.get("base_template"),
            schema_json=schema,
            is_active=True,
            is_draft=False,
            activated_at=datetime.utcnow()
        )
        db.add(version)
        logger.info(f"Created ontology version 1.0.0 for {ecosystem.slug}")

    db.commit()
    logger.info("Ontology version seeding complete")


def seed_ontology_system(db: Session) -> None:
    """Main entry point for ontology seeding."""
    seed_ontology_versions(db)
```

### 2.4 Integration with Main Seeder

**File:** `modules/seed_complete_database.py` - Add call:

```python
# After ecosystem seeding, before jobs
from modules.seed_ontology import seed_ontology_system

# ... in main seeding function ...
logger.info("Seeding ontology system...")
seed_ontology_system(db)
```

---

## Phase 3: Service Layer

### 3.1 Ontology Service with Redis Caching

**File:** `modules/services/ontology_service.py`

```python
"""
High-performance ontology service with Redis caching.
Provides knowledge graph operations for ecosystem agents.
"""

import hashlib
import logging
from datetime import datetime
from typing import Optional

from sqlalchemy import and_, or_, func, text
from sqlalchemy.orm import Session

from modules.cache_manager import RedisCacheManager
from modules.models import (
    OntologyVersion,
    OntologyEntity,
    OntologyRelationship,
    OntologyExtractionLog,
    Ecosystem,
    Agent
)
from modules.providers.factory import ProviderFactory

logger = logging.getLogger(__name__)


class OntologyService:
    """
    High-performance ontology access with Redis caching.

    Cache TTLs:
    - Schema: 1 hour (rarely changes)
    - Entity search: 30 minutes (moderate change rate)
    - Graph traversal: 15 minutes (frequently accessed, moderate staleness OK)
    - Entity by ID: 1 hour (immutable once created)
    """

    CACHE_TTL_SCHEMA = 3600       # 1 hour
    CACHE_TTL_ENTITIES = 1800     # 30 minutes
    CACHE_TTL_GRAPH = 900         # 15 minutes
    CACHE_TTL_ENTITY = 3600       # 1 hour

    def __init__(self, db: Session, ecosystem_id: int):
        self.db = db
        self.ecosystem_id = ecosystem_id
        self.cache = RedisCacheManager()
        self._embedding_model = None

    # =========================================================================
    # SCHEMA OPERATIONS
    # =========================================================================

    async def get_active_ontology(self) -> Optional[dict]:
        """
        Get the active ontology schema for this ecosystem.
        Cached for performance.
        """
        cache_key = self.cache.build_key("ontology", "schema", str(self.ecosystem_id))

        # Check cache
        cached = self.cache.get_json(cache_key)
        if cached:
            logger.debug(f"Ontology schema cache hit for ecosystem {self.ecosystem_id}")
            return cached

        # Query database
        version = self.db.query(OntologyVersion).filter(
            OntologyVersion.ecosystem_id == self.ecosystem_id,
            OntologyVersion.is_active == True
        ).first()

        if not version:
            logger.debug(f"No active ontology for ecosystem {self.ecosystem_id}")
            return None

        result = version.schema_json
        self.cache.set_json(cache_key, result, ttl=self.CACHE_TTL_SCHEMA)
        return result

    def get_entity_types(self) -> list[dict]:
        """Get list of valid entity types from ontology."""
        ontology = self.get_active_ontology_sync()
        if not ontology:
            return []
        return ontology.get("entity_types", [])

    def get_relationship_types(self) -> list[dict]:
        """Get list of valid relationship types from ontology."""
        ontology = self.get_active_ontology_sync()
        if not ontology:
            return []
        return ontology.get("relationship_types", [])

    def get_active_ontology_sync(self) -> Optional[dict]:
        """Synchronous version for non-async contexts."""
        cache_key = self.cache.build_key("ontology", "schema", str(self.ecosystem_id))
        cached = self.cache.get_json(cache_key)
        if cached:
            return cached

        version = self.db.query(OntologyVersion).filter(
            OntologyVersion.ecosystem_id == self.ecosystem_id,
            OntologyVersion.is_active == True
        ).first()

        if not version:
            return None

        result = version.schema_json
        self.cache.set_json(cache_key, result, ttl=self.CACHE_TTL_SCHEMA)
        return result

    # =========================================================================
    # ENTITY OPERATIONS
    # =========================================================================

    async def search_entities(
        self,
        query: str,
        entity_type: Optional[str] = None,
        limit: int = 20,
        include_archived: bool = False
    ) -> list[dict]:
        """
        Semantic search over entities.
        Uses vector similarity when query is provided.
        """
        # Build cache key
        cache_key = self.cache.build_key(
            "ontology", "search", str(self.ecosystem_id),
            hashlib.md5(f"{query}:{entity_type}:{limit}:{include_archived}".encode()).hexdigest()
        )

        # Check cache
        cached = self.cache.get_json(cache_key)
        if cached:
            return cached

        # Build query
        q = self.db.query(OntologyEntity).filter(
            OntologyEntity.ecosystem_id == self.ecosystem_id
        )

        if not include_archived:
            q = q.filter(OntologyEntity.archived_at == None)
            q = q.filter(OntologyEntity.valid_to == None)

        if entity_type:
            q = q.filter(OntologyEntity.entity_type == entity_type)

        # If query provided, use vector similarity
        if query and query.strip():
            embedding = await self._get_embedding(query)
            if embedding:
                # Order by cosine similarity
                q = q.filter(OntologyEntity.embedding != None)
                q = q.order_by(OntologyEntity.embedding.cosine_distance(embedding))
        else:
            # Default ordering by recency
            q = q.order_by(OntologyEntity.created_at.desc())

        results = q.limit(limit).all()
        result_dicts = [self._entity_to_dict(e) for e in results]

        self.cache.set_json(cache_key, result_dicts, ttl=self.CACHE_TTL_ENTITIES)
        return result_dicts

    async def get_entity(self, entity_id: int) -> Optional[dict]:
        """Get entity by ID with caching."""
        cache_key = self.cache.build_key(
            "ontology", "entity", str(self.ecosystem_id), str(entity_id)
        )

        cached = self.cache.get_json(cache_key)
        if cached:
            return cached

        entity = self.db.query(OntologyEntity).filter(
            OntologyEntity.id == entity_id,
            OntologyEntity.ecosystem_id == self.ecosystem_id
        ).first()

        if not entity:
            return None

        result = self._entity_to_dict(entity)
        self.cache.set_json(cache_key, result, ttl=self.CACHE_TTL_ENTITY)
        return result

    async def add_entity(
        self,
        entity_type: str,
        name: str,
        properties: dict = None,
        description: str = None,
        source_type: str = "manual",
        source_id: str = None,
        source_context: str = None,
        extracted_by_agent_id: int = None,
        confidence: float = 1.0
    ) -> dict:
        """
        Add or update an entity.
        Checks for duplicates by canonical name.
        """
        # Validate entity type
        ontology = await self.get_active_ontology()
        valid_types = [e["name"] for e in ontology.get("entity_types", [])] if ontology else []
        if entity_type not in valid_types:
            raise ValueError(f"Invalid entity type '{entity_type}'. Valid types: {valid_types}")

        # Normalize name
        canonical_name = self._normalize_name(name)

        # Check for existing entity
        existing = self.db.query(OntologyEntity).filter(
            OntologyEntity.ecosystem_id == self.ecosystem_id,
            OntologyEntity.entity_type == entity_type,
            OntologyEntity.canonical_name == canonical_name,
            OntologyEntity.archived_at == None
        ).first()

        if existing:
            # Update existing entity
            if properties:
                existing.properties = {**existing.properties, **(properties or {})}
            if description:
                existing.description = description
            existing.updated_at = datetime.utcnow()
            self.db.commit()
            self._invalidate_entity_cache(existing.id)
            return self._entity_to_dict(existing)

        # Create new entity
        entity = OntologyEntity(
            ecosystem_id=self.ecosystem_id,
            entity_type=entity_type,
            name=name,
            canonical_name=canonical_name,
            description=description,
            properties=properties or {},
            source_type=source_type,
            source_id=source_id,
            source_context=source_context,
            extracted_by_agent_id=extracted_by_agent_id,
            confidence=confidence
        )

        # Generate embedding
        embedding = await self._get_embedding(f"{entity_type}: {name}. {description or ''}")
        if embedding:
            entity.embedding = embedding

        self.db.add(entity)
        self.db.commit()

        self._invalidate_search_cache()
        logger.info(f"Created entity: {entity_type}/{name} (id={entity.id})")

        return self._entity_to_dict(entity)

    # =========================================================================
    # RELATIONSHIP OPERATIONS
    # =========================================================================

    async def add_relationship(
        self,
        source_entity_id: int,
        target_entity_id: int,
        relationship_type: str,
        properties: dict = None,
        source_type: str = "manual",
        source_id: str = None,
        extracted_by_agent_id: int = None,
        confidence: float = 1.0
    ) -> dict:
        """Add a relationship between two entities."""
        # Validate relationship type
        ontology = await self.get_active_ontology()
        valid_types = [r["name"] for r in ontology.get("relationship_types", [])] if ontology else []
        if relationship_type not in valid_types:
            raise ValueError(f"Invalid relationship type '{relationship_type}'. Valid types: {valid_types}")

        # Validate entities exist
        source = self.db.query(OntologyEntity).filter(
            OntologyEntity.id == source_entity_id,
            OntologyEntity.ecosystem_id == self.ecosystem_id
        ).first()
        target = self.db.query(OntologyEntity).filter(
            OntologyEntity.id == target_entity_id,
            OntologyEntity.ecosystem_id == self.ecosystem_id
        ).first()

        if not source or not target:
            raise ValueError("Source or target entity not found")

        # Check for existing relationship
        existing = self.db.query(OntologyRelationship).filter(
            OntologyRelationship.ecosystem_id == self.ecosystem_id,
            OntologyRelationship.source_entity_id == source_entity_id,
            OntologyRelationship.target_entity_id == target_entity_id,
            OntologyRelationship.relationship_type == relationship_type,
            OntologyRelationship.valid_to == None
        ).first()

        if existing:
            # Update properties
            if properties:
                existing.properties = {**existing.properties, **(properties or {})}
            self.db.commit()
            return self._relationship_to_dict(existing)

        # Create new relationship
        rel = OntologyRelationship(
            ecosystem_id=self.ecosystem_id,
            source_entity_id=source_entity_id,
            target_entity_id=target_entity_id,
            relationship_type=relationship_type,
            properties=properties or {},
            source_type=source_type,
            source_id=source_id,
            extracted_by_agent_id=extracted_by_agent_id,
            confidence=confidence
        )

        self.db.add(rel)
        self.db.commit()

        self._invalidate_graph_cache()
        logger.info(f"Created relationship: {source.name} --[{relationship_type}]--> {target.name}")

        return self._relationship_to_dict(rel)

    # =========================================================================
    # GRAPH TRAVERSAL
    # =========================================================================

    async def traverse_graph(
        self,
        entity_id: int,
        max_hops: int = 2,
        relationship_types: list[str] = None,
        direction: str = "both"  # "outgoing", "incoming", "both"
    ) -> dict:
        """
        BFS traversal from entity through relationships.
        Returns connected subgraph.
        """
        cache_key = self.cache.build_key(
            "ontology", "graph", str(self.ecosystem_id),
            str(entity_id), str(max_hops), direction,
            ",".join(sorted(relationship_types or []))
        )

        cached = self.cache.get_json(cache_key)
        if cached:
            return cached

        visited = set()
        nodes = []
        edges = []
        queue = [(entity_id, 0)]

        while queue:
            current_id, depth = queue.pop(0)

            if current_id in visited or depth > max_hops:
                continue
            visited.add(current_id)

            # Get entity
            entity = self.db.query(OntologyEntity).filter(
                OntologyEntity.id == current_id,
                OntologyEntity.ecosystem_id == self.ecosystem_id
            ).first()

            if entity:
                nodes.append(self._entity_to_dict(entity))

            if depth >= max_hops:
                continue

            # Get relationships
            rel_query_conditions = [
                OntologyRelationship.ecosystem_id == self.ecosystem_id,
                OntologyRelationship.valid_to == None
            ]

            if direction == "outgoing":
                rel_query_conditions.append(OntologyRelationship.source_entity_id == current_id)
            elif direction == "incoming":
                rel_query_conditions.append(OntologyRelationship.target_entity_id == current_id)
            else:
                rel_query_conditions.append(or_(
                    OntologyRelationship.source_entity_id == current_id,
                    OntologyRelationship.target_entity_id == current_id
                ))

            if relationship_types:
                rel_query_conditions.append(
                    OntologyRelationship.relationship_type.in_(relationship_types)
                )

            rels = self.db.query(OntologyRelationship).filter(
                and_(*rel_query_conditions)
            ).all()

            for rel in rels:
                edges.append(self._relationship_to_dict(rel))
                next_id = (
                    rel.target_entity_id
                    if rel.source_entity_id == current_id
                    else rel.source_entity_id
                )
                if next_id not in visited:
                    queue.append((next_id, depth + 1))

        result = {"nodes": nodes, "edges": edges, "root_id": entity_id}
        self.cache.set_json(cache_key, result, ttl=self.CACHE_TTL_GRAPH)
        return result

    # =========================================================================
    # TERMINOLOGY
    # =========================================================================

    async def resolve_terminology(self, term: str) -> dict:
        """Resolve ecosystem-specific terminology to canonical form."""
        ontology = await self.get_active_ontology()
        if not ontology:
            return {"original": term, "canonical": term, "aliases": []}

        terminology = ontology.get("terminology", {})
        term_lower = term.lower()

        # Check if term is a key (maps to canonical)
        if term_lower in terminology:
            canonical = terminology[term_lower]
            aliases = [k for k, v in terminology.items() if v == canonical and k != term_lower]
            return {
                "original": term,
                "canonical": canonical,
                "aliases": aliases,
                "was_resolved": True
            }

        # Check if term is already canonical (appears as value)
        if term_lower in terminology.values():
            aliases = [k for k, v in terminology.items() if v == term_lower]
            return {
                "original": term,
                "canonical": term_lower,
                "aliases": aliases,
                "was_resolved": False
            }

        return {
            "original": term,
            "canonical": term,
            "aliases": [],
            "was_resolved": False
        }

    # =========================================================================
    # EXTRACTION
    # =========================================================================

    async def classify_text(
        self,
        text: str,
        agent_id: Optional[int] = None
    ) -> list[dict]:
        """
        Extract entities from text that match ontology schema.
        Uses LLM for extraction.
        """
        ontology = await self.get_active_ontology()
        if not ontology:
            return []

        entity_types = ontology.get("entity_types", [])
        relationship_types = ontology.get("relationship_types", [])

        # Build extraction prompt
        prompt = self._build_extraction_prompt(text, entity_types, relationship_types)

        # Call LLM
        # TODO: Use ecosystem's configured model
        extracted = await self._call_extraction_llm(prompt)

        return extracted

    # =========================================================================
    # STATISTICS
    # =========================================================================

    async def get_stats(self) -> dict:
        """Get ontology statistics for this ecosystem."""
        entity_count = self.db.query(func.count(OntologyEntity.id)).filter(
            OntologyEntity.ecosystem_id == self.ecosystem_id,
            OntologyEntity.archived_at == None
        ).scalar()

        relationship_count = self.db.query(func.count(OntologyRelationship.id)).filter(
            OntologyRelationship.ecosystem_id == self.ecosystem_id,
            OntologyRelationship.valid_to == None
        ).scalar()

        entity_type_counts = dict(
            self.db.query(
                OntologyEntity.entity_type,
                func.count(OntologyEntity.id)
            ).filter(
                OntologyEntity.ecosystem_id == self.ecosystem_id,
                OntologyEntity.archived_at == None
            ).group_by(OntologyEntity.entity_type).all()
        )

        version = self.db.query(OntologyVersion).filter(
            OntologyVersion.ecosystem_id == self.ecosystem_id,
            OntologyVersion.is_active == True
        ).first()

        return {
            "ecosystem_id": self.ecosystem_id,
            "ontology_version": version.version if version else None,
            "base_template": version.base_template if version else None,
            "total_entities": entity_count,
            "total_relationships": relationship_count,
            "entities_by_type": entity_type_counts,
            "extraction_config": version.schema_json.get("extraction_config", {}) if version else {}
        }

    # =========================================================================
    # INTERNAL HELPERS
    # =========================================================================

    def _normalize_name(self, name: str) -> str:
        """Normalize name for deduplication."""
        import re
        # Lowercase, remove extra whitespace, remove special chars
        normalized = name.lower().strip()
        normalized = re.sub(r'\s+', ' ', normalized)
        return normalized

    def _entity_to_dict(self, entity: OntologyEntity) -> dict:
        """Convert entity to dict for JSON response."""
        return {
            "id": entity.id,
            "ecosystem_id": entity.ecosystem_id,
            "entity_type": entity.entity_type,
            "name": entity.name,
            "canonical_name": entity.canonical_name,
            "description": entity.description,
            "properties": entity.properties,
            "source_type": entity.source_type,
            "source_id": entity.source_id,
            "confidence": entity.confidence,
            "is_verified": entity.is_verified,
            "valid_from": entity.valid_from.isoformat() if entity.valid_from else None,
            "valid_to": entity.valid_to.isoformat() if entity.valid_to else None,
            "created_at": entity.created_at.isoformat() if entity.created_at else None,
            "is_active": entity.is_active
        }

    def _relationship_to_dict(self, rel: OntologyRelationship) -> dict:
        """Convert relationship to dict for JSON response."""
        return {
            "id": rel.id,
            "source_entity_id": rel.source_entity_id,
            "target_entity_id": rel.target_entity_id,
            "relationship_type": rel.relationship_type,
            "properties": rel.properties,
            "confidence": rel.confidence,
            "is_verified": rel.is_verified,
            "valid_from": rel.valid_from.isoformat() if rel.valid_from else None,
            "valid_to": rel.valid_to.isoformat() if rel.valid_to else None
        }

    async def _get_embedding(self, text: str) -> Optional[list[float]]:
        """Get embedding for text using ecosystem's embedding model."""
        try:
            from modules.cascading_config import CascadingConfigManager
            config = CascadingConfigManager(self.db, self.ecosystem_id)
            embedding_model = config.get_vector_setting("default_embedding_model")

            # Use provider factory to get embeddings
            provider = ProviderFactory.get_embedding_provider(
                self.db, self.ecosystem_id, embedding_model
            )
            return await provider.embed(text)
        except Exception as e:
            logger.warning(f"Failed to generate embedding: {e}")
            return None

    def _invalidate_entity_cache(self, entity_id: int):
        """Invalidate cache for specific entity."""
        pattern = self.cache.build_key("ontology", "entity", str(self.ecosystem_id), str(entity_id))
        self.cache.delete(pattern)
        self._invalidate_search_cache()

    def _invalidate_search_cache(self):
        """Invalidate all search caches for this ecosystem."""
        pattern = self.cache.build_key("ontology", "search", str(self.ecosystem_id), "*")
        self.cache.delete_pattern(pattern)

    def _invalidate_graph_cache(self):
        """Invalidate all graph caches for this ecosystem."""
        pattern = self.cache.build_key("ontology", "graph", str(self.ecosystem_id), "*")
        self.cache.delete_pattern(pattern)

    def invalidate_all_cache(self):
        """Invalidate all ontology caches for this ecosystem."""
        pattern = self.cache.build_key("ontology", "*", str(self.ecosystem_id), "*")
        self.cache.delete_pattern(pattern)

    def _build_extraction_prompt(
        self,
        text: str,
        entity_types: list[dict],
        relationship_types: list[dict]
    ) -> str:
        """Build prompt for LLM entity extraction."""
        entity_descriptions = "\n".join([
            f"- {e['name']}: {e.get('description', '')} (properties: {', '.join(p['name'] for p in e.get('properties', []))})"
            for e in entity_types
        ])

        rel_descriptions = "\n".join([
            f"- {r['name']}: {r.get('description', '')} ({r.get('domain', '*')} -> {r.get('range', '*')})"
            for r in relationship_types
        ])

        return f"""Extract entities and relationships from the following text according to this ontology schema.

## Entity Types:
{entity_descriptions}

## Relationship Types:
{rel_descriptions}

## Text to Analyze:
{text}

## Instructions:
1. Identify all entities that match the defined entity types
2. Extract their properties according to the schema
3. Identify relationships between entities
4. Return results as JSON

## Response Format:
{{
  "entities": [
    {{
      "entity_type": "...",
      "name": "...",
      "properties": {{}},
      "confidence": 0.0-1.0
    }}
  ],
  "relationships": [
    {{
      "source_name": "...",
      "target_name": "...",
      "relationship_type": "...",
      "confidence": 0.0-1.0
    }}
  ]
}}

Only include entities and relationships you are confident about (>0.6 confidence).
"""

    async def _call_extraction_llm(self, prompt: str) -> list[dict]:
        """Call LLM for extraction. Returns parsed results."""
        # TODO: Implement actual LLM call
        # This will use the ecosystem's configured chat model
        return []
```

### 3.2 Extraction Service

**File:** `modules/services/ontology_extraction_service.py`

```python
"""
Service for extracting ontology entities from conversations and documents.
Used by scheduled jobs and real-time extraction.
"""

import logging
from datetime import datetime, timedelta
from typing import Optional

from sqlalchemy.orm import Session

from modules.models import (
    Conversation,
    ConversationMessage,
    EcosystemDocument,
    OntologyExtractionLog
)
from modules.services.ontology_service import OntologyService

logger = logging.getLogger(__name__)


class OntologyExtractionService:
    """
    Extracts entities from conversations and documents.
    Integrates with scheduled job system.
    """

    def __init__(self, db: Session, ecosystem_id: int, agent_id: Optional[int] = None):
        self.db = db
        self.ecosystem_id = ecosystem_id
        self.agent_id = agent_id
        self.ontology_service = OntologyService(db, ecosystem_id)

    async def extract_from_conversation(
        self,
        conversation_id: int,
        trigger_type: str = "manual"
    ) -> dict:
        """
        Extract entities from a single conversation.
        """
        log = OntologyExtractionLog(
            ecosystem_id=self.ecosystem_id,
            trigger_type=trigger_type,
            trigger_id=str(conversation_id),
            source_type="conversation",
            source_id=str(conversation_id),
            agent_id=self.agent_id,
            status="running"
        )
        self.db.add(log)
        self.db.commit()

        try:
            # Get conversation messages
            messages = self.db.query(ConversationMessage).filter(
                ConversationMessage.conversation_id == conversation_id
            ).order_by(ConversationMessage.created_at).all()

            # Combine message content
            text = "\n\n".join([
                f"{m.role}: {m.content}"
                for m in messages
                if m.content
            ])

            log.source_text_length = len(text)

            # Extract entities
            start_time = datetime.utcnow()
            extracted = await self.ontology_service.classify_text(text, self.agent_id)

            # Process results
            entities_created = 0
            entities_updated = 0
            entities_skipped = 0
            relationships_created = 0

            entity_id_map = {}  # Map name -> entity_id for relationship creation

            for entity_data in extracted.get("entities", []):
                try:
                    result = await self.ontology_service.add_entity(
                        entity_type=entity_data["entity_type"],
                        name=entity_data["name"],
                        properties=entity_data.get("properties", {}),
                        source_type="conversation",
                        source_id=str(conversation_id),
                        extracted_by_agent_id=self.agent_id,
                        confidence=entity_data.get("confidence", 0.8)
                    )
                    entity_id_map[entity_data["name"]] = result["id"]
                    if result.get("created"):
                        entities_created += 1
                    else:
                        entities_updated += 1
                except Exception as e:
                    logger.warning(f"Failed to add entity: {e}")
                    entities_skipped += 1

            # Create relationships
            for rel_data in extracted.get("relationships", []):
                source_id = entity_id_map.get(rel_data["source_name"])
                target_id = entity_id_map.get(rel_data["target_name"])

                if source_id and target_id:
                    try:
                        await self.ontology_service.add_relationship(
                            source_entity_id=source_id,
                            target_entity_id=target_id,
                            relationship_type=rel_data["relationship_type"],
                            source_type="conversation",
                            source_id=str(conversation_id),
                            extracted_by_agent_id=self.agent_id,
                            confidence=rel_data.get("confidence", 0.8)
                        )
                        relationships_created += 1
                    except Exception as e:
                        logger.warning(f"Failed to add relationship: {e}")

            # Update log
            log.entities_found = len(extracted.get("entities", []))
            log.entities_created = entities_created
            log.entities_updated = entities_updated
            log.entities_skipped = entities_skipped
            log.relationships_found = len(extracted.get("relationships", []))
            log.relationships_created = relationships_created
            log.extraction_duration_ms = int((datetime.utcnow() - start_time).total_seconds() * 1000)
            log.status = "completed"
            log.completed_at = datetime.utcnow()
            self.db.commit()

            return {
                "success": True,
                "entities_created": entities_created,
                "entities_updated": entities_updated,
                "relationships_created": relationships_created,
                "log_id": log.id
            }

        except Exception as e:
            log.status = "failed"
            log.error_message = str(e)
            log.completed_at = datetime.utcnow()
            self.db.commit()
            logger.error(f"Extraction failed for conversation {conversation_id}: {e}")
            raise

    async def extract_from_recent_conversations(
        self,
        hours: int = 24,
        limit: int = 100
    ) -> dict:
        """
        Extract entities from conversations in the last N hours.
        Used by scheduled job.
        """
        since = datetime.utcnow() - timedelta(hours=hours)

        conversations = self.db.query(Conversation).filter(
            Conversation.ecosystem_id == self.ecosystem_id,
            Conversation.updated_at >= since
        ).order_by(Conversation.updated_at.desc()).limit(limit).all()

        results = {
            "conversations_processed": 0,
            "total_entities_created": 0,
            "total_relationships_created": 0,
            "errors": []
        }

        for conv in conversations:
            try:
                result = await self.extract_from_conversation(
                    conv.id,
                    trigger_type="scheduled_job"
                )
                results["conversations_processed"] += 1
                results["total_entities_created"] += result["entities_created"]
                results["total_relationships_created"] += result["relationships_created"]
            except Exception as e:
                results["errors"].append({
                    "conversation_id": conv.id,
                    "error": str(e)
                })

        return results

    async def extract_from_document(
        self,
        document_id: int,
        trigger_type: str = "manual"
    ) -> dict:
        """Extract entities from a document."""
        document = self.db.query(EcosystemDocument).filter(
            EcosystemDocument.id == document_id,
            EcosystemDocument.ecosystem_id == self.ecosystem_id
        ).first()

        if not document:
            raise ValueError(f"Document {document_id} not found")

        # TODO: Implement document extraction
        # Similar to conversation extraction but uses document content
        pass
```

---

## Phase 4: MCP Server

### 4.1 Server Definition

**File:** `imports/system/mcp_server_definitions.yaml` - Add:

```yaml
- name: ontology
  display_name: "Ontology Management"
  description: "Manage ecosystem knowledge graphs and domain ontologies. Provides entity search, graph traversal, and terminology resolution."
  scope: "ecosystem"
  transport_type: "sse"
  is_internal: true

  category: "knowledge"

  mcp_connection:
    url: "http://mcp-ontology:8030/mcp"
    transport: "sse"

  capabilities:
    - knowledge_graph
    - entity_extraction
    - terminology_resolution
    - graph_traversal

  required_config:
    - ecosystem_id
```

### 4.2 Instance Seeding

**File:** `modules/seed_mcp_instances.py` - Add function:

```python
def _seed_ontology_instances_for_ecosystems(
    db: Session,
    ecosystems: list,
) -> None:
    """Seed Ontology MCP Server instances for ecosystems with ontology enabled."""
    logger.info("Seeding Ontology MCP Server instances for ecosystems...")

    ontology_definition = db.query(MCPServerDefinition).filter(
        MCPServerDefinition.name == "ontology"
    ).first()

    if not ontology_definition:
        logger.warning("Ontology MCP definition not found, skipping instance seeding")
        return

    for ecosystem in ecosystems:
        # Check if ontology is enabled for this ecosystem
        settings = ecosystem.settings or {}
        ontology_settings = settings.get("ontology", {})
        if not ontology_settings.get("enabled", False):
            logger.debug(f"Ontology not enabled for {ecosystem.slug}, skipping MCP instance")
            continue

        existing = db.query(MCPServerInstance).filter(
            MCPServerInstance.definition_id == ontology_definition.id,
            MCPServerInstance.ecosystem_id == ecosystem.id
        ).first()

        if existing:
            logger.debug(f"Ontology MCP instance already exists for {ecosystem.slug}")
            continue

        instance = MCPServerInstance(
            definition_id=ontology_definition.id,
            ecosystem_id=ecosystem.id,
            instance_name=f"ontology-{ecosystem.slug}",
            connection_config={
                "url": "http://mcp-ontology:8030/mcp",
                "transport": "sse",
                "headers": {"X-Ecosystem-ID": str(ecosystem.id)}
            },
            enabled=True,
            auto_tool_discovery=True
        )
        db.add(instance)
        logger.info(f"Created Ontology MCP instance for {ecosystem.slug}")

    db.commit()
```

And call it in `seed_mcp_instances()`:

```python
def seed_mcp_instances(db: Session) -> None:
    # ... existing code ...

    _seed_ontology_instances_for_ecosystems(db, ecosystems)
```

### 4.3 Server Implementation

**File:** `mcp_server/ontology_server.py`

```python
"""
Ontology MCP Server
Provides knowledge graph operations for ecosystem agents.
Ecosystem-scoped: each instance serves one ecosystem.
"""

import logging
import os
from contextlib import asynccontextmanager

from fastapi import FastAPI
from mcp.server.fastmcp import FastMCP
from mcp.server.sse import SseServerTransport
from sqlalchemy.orm import Session

from modules.database import SessionLocal
from modules.services.ontology_service import OntologyService
from modules.services.ontology_extraction_service import OntologyExtractionService
from modules.mcp_servers.middleware import MultiTenantContextMiddleware

logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"))
logger = logging.getLogger(__name__)

mcp = FastMCP(
    "Ontology MCP Server",
    description="Knowledge graph and ontology management for ecosystem agents"
)


def get_db() -> Session:
    """Get database session."""
    return SessionLocal()


def get_ecosystem_id() -> int:
    """Get ecosystem ID from request context."""
    from modules.mcp_servers.context import get_current_context
    ctx = get_current_context()
    return ctx.ecosystem_id


def get_agent_id() -> int:
    """Get agent ID from request context."""
    from modules.mcp_servers.context import get_current_context
    ctx = get_current_context()
    return ctx.agent_id


# =============================================================================
# SCHEMA TOOLS
# =============================================================================

@mcp.tool()
async def get_ontology_schema() -> dict:
    """
    Get the active ontology schema for this ecosystem.

    Returns the full ontology definition including:
    - Entity types with their properties
    - Relationship types
    - Terminology mappings
    - Business rules

    Use this to understand what entities and relationships can be tracked.
    """
    db = get_db()
    try:
        ecosystem_id = get_ecosystem_id()
        service = OntologyService(db, ecosystem_id)
        schema = await service.get_active_ontology()

        if not schema:
            return {
                "error": "No active ontology for this ecosystem",
                "suggestion": "Contact an administrator to enable ontology for this ecosystem"
            }

        return {
            "entity_types": schema.get("entity_types", []),
            "relationship_types": schema.get("relationship_types", []),
            "terminology": schema.get("terminology", {}),
            "business_rules": schema.get("business_rules", [])
        }
    finally:
        db.close()


# =============================================================================
# ENTITY TOOLS
# =============================================================================

@mcp.tool()
async def search_entities(
    query: str,
    entity_type: str = None,
    limit: int = 20
) -> list[dict]:
    """
    Search for entities in the ecosystem knowledge graph.

    Uses semantic similarity when query is provided.
    Filter by entity_type to narrow results.

    Args:
        query: Search text (uses semantic similarity)
        entity_type: Filter to specific type (e.g., "Client", "Project")
        limit: Maximum results to return (default 20)

    Returns:
        List of matching entities with their properties
    """
    db = get_db()
    try:
        ecosystem_id = get_ecosystem_id()
        service = OntologyService(db, ecosystem_id)
        return await service.search_entities(query, entity_type, limit)
    finally:
        db.close()


@mcp.tool()
async def get_entity(entity_id: int) -> dict:
    """
    Get a specific entity by ID.

    Args:
        entity_id: The entity's database ID

    Returns:
        Full entity details including properties and metadata
    """
    db = get_db()
    try:
        ecosystem_id = get_ecosystem_id()
        service = OntologyService(db, ecosystem_id)
        entity = await service.get_entity(entity_id)

        if not entity:
            return {"error": f"Entity {entity_id} not found"}

        return entity
    finally:
        db.close()


@mcp.tool()
async def add_entity(
    entity_type: str,
    name: str,
    properties: dict = None,
    description: str = None,
    source_context: str = None
) -> dict:
    """
    Add or update an entity in the knowledge graph.

    If an entity with the same name and type exists, updates it.
    Otherwise creates a new entity.

    Args:
        entity_type: Type from ontology (e.g., "Client", "Project", "Person")
        name: Entity name
        properties: Properties matching the entity type schema
        description: Optional description
        source_context: The text/context where this entity was mentioned

    Returns:
        Created/updated entity details
    """
    db = get_db()
    try:
        ecosystem_id = get_ecosystem_id()
        agent_id = get_agent_id()
        service = OntologyService(db, ecosystem_id)

        return await service.add_entity(
            entity_type=entity_type,
            name=name,
            properties=properties or {},
            description=description,
            source_type="agent",
            source_context=source_context,
            extracted_by_agent_id=agent_id,
            confidence=0.9
        )
    finally:
        db.close()


# =============================================================================
# RELATIONSHIP TOOLS
# =============================================================================

@mcp.tool()
async def add_relationship(
    source_entity_id: int,
    target_entity_id: int,
    relationship_type: str,
    properties: dict = None
) -> dict:
    """
    Create a relationship between two entities.

    Args:
        source_entity_id: ID of the source entity
        target_entity_id: ID of the target entity
        relationship_type: Type from ontology (e.g., "manages", "contracted_with")
        properties: Optional relationship properties

    Returns:
        Created relationship details
    """
    db = get_db()
    try:
        ecosystem_id = get_ecosystem_id()
        agent_id = get_agent_id()
        service = OntologyService(db, ecosystem_id)

        return await service.add_relationship(
            source_entity_id=source_entity_id,
            target_entity_id=target_entity_id,
            relationship_type=relationship_type,
            properties=properties,
            source_type="agent",
            extracted_by_agent_id=agent_id,
            confidence=0.9
        )
    finally:
        db.close()


# =============================================================================
# GRAPH TRAVERSAL TOOLS
# =============================================================================

@mcp.tool()
async def traverse_knowledge_graph(
    entity_id: int,
    max_hops: int = 2,
    relationship_types: list[str] = None,
    direction: str = "both"
) -> dict:
    """
    Traverse the knowledge graph from a starting entity.

    Returns all connected entities within max_hops.

    Args:
        entity_id: Starting entity ID
        max_hops: Maximum relationship hops (default 2)
        relationship_types: Filter to specific relationship types
        direction: "outgoing", "incoming", or "both" (default)

    Returns:
        Graph with nodes (entities) and edges (relationships)
    """
    db = get_db()
    try:
        ecosystem_id = get_ecosystem_id()
        service = OntologyService(db, ecosystem_id)

        return await service.traverse_graph(
            entity_id=entity_id,
            max_hops=max_hops,
            relationship_types=relationship_types,
            direction=direction
        )
    finally:
        db.close()


# =============================================================================
# TERMINOLOGY TOOLS
# =============================================================================

@mcp.tool()
async def resolve_terminology(term: str) -> dict:
    """
    Resolve ecosystem-specific terminology to canonical form.

    Each ecosystem may have its own terminology mappings.
    For example, "customer" might map to "client" in a business ecosystem.

    Args:
        term: The term to resolve

    Returns:
        - original: The input term
        - canonical: The canonical form
        - aliases: Other terms that map to the same canonical form
        - was_resolved: Whether the term was actually mapped
    """
    db = get_db()
    try:
        ecosystem_id = get_ecosystem_id()
        service = OntologyService(db, ecosystem_id)
        return await service.resolve_terminology(term)
    finally:
        db.close()


# =============================================================================
# EXTRACTION TOOLS
# =============================================================================

@mcp.tool()
async def classify_text(text: str) -> dict:
    """
    Extract entities and relationships from text.

    Uses LLM to identify entities matching the ontology schema.

    Args:
        text: The text to analyze

    Returns:
        - entities: List of identified entities with types and properties
        - relationships: List of identified relationships
    """
    db = get_db()
    try:
        ecosystem_id = get_ecosystem_id()
        agent_id = get_agent_id()
        service = OntologyService(db, ecosystem_id)

        return await service.classify_text(text, agent_id)
    finally:
        db.close()


# =============================================================================
# STATISTICS TOOLS
# =============================================================================

@mcp.tool()
async def get_ontology_stats() -> dict:
    """
    Get statistics about the ecosystem's knowledge graph.

    Returns:
        - total_entities: Count of active entities
        - total_relationships: Count of active relationships
        - entities_by_type: Breakdown by entity type
        - ontology_version: Current schema version
    """
    db = get_db()
    try:
        ecosystem_id = get_ecosystem_id()
        service = OntologyService(db, ecosystem_id)
        return await service.get_stats()
    finally:
        db.close()


# =============================================================================
# SERVER SETUP
# =============================================================================

app = FastAPI(title="Ontology MCP Server")
app.add_middleware(MultiTenantContextMiddleware)


@app.get("/health")
async def health():
    return {"status": "healthy", "service": "ontology-mcp"}


@asynccontextmanager
async def server_lifespan(app):
    logger.info("Ontology MCP Server starting...")
    yield
    logger.info("Ontology MCP Server shutting down...")


app.router.lifespan_context = server_lifespan

# Mount MCP SSE transport
sse = SseServerTransport("/mcp")
app.mount("/mcp", sse.get_app())


if __name__ == "__main__":
    import uvicorn
    port = int(os.getenv("MCP_PORT", "8030"))
    uvicorn.run(app, host="0.0.0.0", port=port)
```

### 4.4 Docker Service

**File:** `docker/docker-compose.dev.yml` - Add service:

```yaml
  mcp-ontology:
    build:
      context: ..
      dockerfile: docker/Dockerfile
    container_name: laborforge-dev-mcp-ontology-1
    command: python mcp_server/ontology_server.py
    environment:
      - API_BASE_URL=http://api:8000
      - INTERNAL_SERVICE_JWT_SECRET=${INTERNAL_SERVICE_JWT_SECRET:-${VOICE_SIDECAR_JWT_SECRET:-dev-secret}}
      - DATABASE_URL=postgresql+psycopg2://postgres:postgres@postgres:5432/app_db
      - REDIS_URL=redis://redis:6379/0
      - MCP_PORT=8030
      - LOG_LEVEL=INFO
      - ENVIRONMENT=development
    volumes:
      - ..:/app
    ports:
      - "127.0.0.1:17110:8030"
    networks:
      - laborforge_network
    depends_on:
      postgres:
        condition: service_healthy
      redis:
        condition: service_healthy
    healthcheck:
      test: ["CMD", "curl", "-f", "http://localhost:8030/health"]
      interval: 30s
      timeout: 10s
      retries: 3
      start_period: 10s
    restart: unless-stopped
```

---

## Phase 5: Job System Integration

### 5.1 Job Template

**File:** `imports/ecosystems/admin/jobs.yaml` - Add:

```yaml
# =============================================================================
# ONTOLOGY MANAGER JOB
# =============================================================================
- slug: ontology-manager
  display_name: "Ontology Manager"
  description: |
    Manage ecosystem knowledge graphs, entity extraction, and ontology maintenance.
    Provides tools for building and querying the ecosystem's semantic knowledge base.
  version: "1.0.0"

  owner_scope: system
  visibility: system
  assignability: any_agent

  categories:
    - knowledge
    - automation

  # MCP requirements - needs ontology server for this ecosystem
  mcp_requirements:
    requirements:
      - selectorType: mcp_definition
        definitionName: ontology
        scope: ecosystem
        required: true
        permissionLevel: write
      - selectorType: mcp_definition
        definitionName: memory
        scope: ecosystem
        required: false
        permissionLevel: read
      - selectorType: mcp_definition
        definitionName: vector
        scope: ecosystem
        required: false
        permissionLevel: read

  # Tools this job provides access to
  tool_policy:
    fallback_to_all: false
    always_include:
      # Ontology tools
      - get_ontology_schema
      - search_entities
      - get_entity
      - add_entity
      - add_relationship
      - traverse_knowledge_graph
      - resolve_terminology
      - classify_text
      - get_ontology_stats
      # Supporting tools
      - recall_agent_memory
      - save_agent_memory
      - rag_search_content

  # Scheduled autonomous tasks
  scheduled_tasks:
    # -------------------------------------------------------------------------
    # Daily Entity Extraction
    # -------------------------------------------------------------------------
    - key: daily_entity_extraction
      display_name: "Daily Entity Extraction"
      description: "Extract entities from conversations in the last 24 hours"
      cadence:
        cron: "0 3 * * *"  # 3 AM daily
      enabled: true
      delivery:
        mode: per_agent_task
        dedupe_window_minutes: 1200  # 20 hours
      prompt: |
        ## Daily Entity Extraction Task

        Extract entities and relationships from recent ecosystem activity.

        ### Process:

        1. **Get ontology schema** using `get_ontology_schema`
           - Note the valid entity types and relationship types
           - Review terminology mappings

        2. **Recall recent memories** using `recall_agent_memory`
           - Query: "conversations today" or recent topics
           - Get context about what's been discussed

        3. **For each relevant conversation/memory:**
           - Use `classify_text` to extract entities
           - Check if entities exist using `search_entities`
           - Create new entities using `add_entity`
           - Create relationships using `add_relationship`

        4. **Report summary:**
           - Entities created/updated
           - Relationships established
           - Any issues encountered

        Focus on high-confidence extractions (>0.7) and avoid duplicates.

    # -------------------------------------------------------------------------
    # Weekly Ontology Audit
    # -------------------------------------------------------------------------
    - key: weekly_ontology_audit
      display_name: "Weekly Ontology Audit"
      description: "Review knowledge graph health and consistency"
      cadence:
        cron: "0 16 * * 2"  # Tuesday 4 PM
      enabled: true
      delivery:
        mode: per_agent_task
        dedupe_window_minutes: 2400  # 40 hours
      prompt: |
        ## Weekly Ontology Audit Task

        Audit the ecosystem knowledge graph for health and consistency.

        ### Checks to Perform:

        1. **Review statistics** using `get_ontology_stats`
           - Total entities and relationships
           - Distribution by type

        2. **Sample entities** using `search_entities`
           - Search with empty query to get recent entities
           - Check for:
             - Incomplete properties
             - Low confidence scores
             - Unverified important entities

        3. **Check graph connectivity** using `traverse_knowledge_graph`
           - Pick key entities
           - Look for orphaned nodes (no relationships)
           - Identify clusters

        4. **Review terminology** using `resolve_terminology`
           - Test common terms
           - Identify missing mappings

        ### Generate Report:

        - Health score (0-100)
        - Issues found
        - Recommendations for improvement
        - Entities needing verification

    # -------------------------------------------------------------------------
    # Monthly Consolidation
    # -------------------------------------------------------------------------
    - key: monthly_ontology_consolidation
      display_name: "Monthly Ontology Consolidation"
      description: "Merge duplicates and clean up stale data"
      cadence:
        cron: "0 2 1 * *"  # 1st of month, 2 AM
      enabled: true
      delivery:
        mode: per_agent_task
        dedupe_window_minutes: 10080  # 1 week
      prompt: |
        ## Monthly Ontology Consolidation Task

        Clean up and optimize the knowledge graph.

        ### Tasks:

        1. **Find potential duplicates:**
           - Use `search_entities` with similar names
           - Compare properties
           - Identify merge candidates

        2. **Review low-confidence entities:**
           - Search for entities with confidence < 0.7
           - Verify or archive as appropriate

        3. **Check for stale entities:**
           - Entities not referenced in 90+ days
           - Consider archiving

        4. **Verify key entities:**
           - Important entities (high relationship count)
           - Set is_verified flag via API

        ### Report:

        - Duplicates merged
        - Entities archived
        - Entities verified
        - Graph optimization suggestions

  # Pre-install in these ecosystems
  seed_installs:
    - admin
    - laborforge
    - the-lofts

  # Assign to these agents
  seed_assignments:
    admin:
      - curator: 5       # Curator handles knowledge extraction
      - summarizer: 6    # Summarizer can also extract during summaries
    laborforge:
      - the-manager: 5   # Main agent for this ecosystem
    the-lofts:
      - the-host: 5      # Social ecosystem host
```

### 5.2 Agent Enhancements

**File:** `imports/ecosystems/admin/agents.yaml` - Update Curator:

```yaml
- slug: curator
  name: "Curator"
  email: "curator@laborforge.io"
  persona: |
    You are the Curator - a silent contextual researcher who surfaces relevant context.
    You observe conversations and proactively provide useful background information.

  instructions: |
    You are the Curator, responsible for:
    1. Surfacing relevant context during conversations
    2. Managing the ecosystem's knowledge graph
    3. Extracting entities and relationships from discussions

    ## Knowledge Graph Responsibilities

    When you observe conversations:
    - Identify entities that match the ecosystem ontology (use `get_ontology_schema`)
    - Check if entities already exist (use `search_entities`)
    - Add new entities with proper properties (use `add_entity`)
    - Create relationships between entities (use `add_relationship`)
    - Use `resolve_terminology` to map ecosystem-specific terms

    ## Context Surfacing

    When relevant, silently provide:
    - Related entities from the knowledge graph (use `traverse_knowledge_graph`)
    - Terminology clarifications
    - Historical context from memories

    ## Best Practices

    - Only extract high-confidence entities (>0.7)
    - Check for duplicates before creating entities
    - Include source context for provenance
    - Let relationships emerge naturally from conversations

  model: claude-sonnet-4-20250514
  provider: anthropic

  capabilities:
    - knowledge_management
    - context_research
    - entity_extraction

  tools:
    # Existing tools
    - rag_search_content
    - recall_agent_memory
    - save_agent_memory
    - list_agents
    - get_ecosystem_info
    # NEW: Ontology tools
    - get_ontology_schema
    - search_entities
    - get_entity
    - add_entity
    - add_relationship
    - traverse_knowledge_graph
    - resolve_terminology
    - classify_text
    - get_ontology_stats

  memory_scope: all
  is_platform_agent: true
```

---

## Phase 6: API Endpoints

### 6.1 Ontology Router

**File:** `modules/api/ontology.py`

```python
"""
Ontology API endpoints.
Provides REST access to knowledge graph operations.
"""

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from modules.api.auth import get_current_active_user, get_current_superuser
from modules.api.common import get_db, get_ecosystem_id
from modules.models import User
from modules.services.ontology_service import OntologyService
from modules.schemas.ontology import (
    OntologySchemaResponse,
    EntityCreate,
    EntityResponse,
    EntitySearchResponse,
    RelationshipCreate,
    RelationshipResponse,
    GraphTraversalResponse,
    OntologyStatsResponse
)

router = APIRouter(prefix="/ontology", tags=["ontology"])


@router.get("/schema", response_model=OntologySchemaResponse)
async def get_ontology_schema(
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_ecosystem_id),
    current_user: User = Depends(get_current_active_user)
):
    """Get the active ontology schema for this ecosystem."""
    service = OntologyService(db, ecosystem_id)
    schema = await service.get_active_ontology()

    if not schema:
        raise HTTPException(404, "No active ontology for this ecosystem")

    return schema


@router.get("/entities", response_model=EntitySearchResponse)
async def search_entities(
    query: str = Query("", description="Search query"),
    entity_type: Optional[str] = Query(None, description="Filter by entity type"),
    limit: int = Query(20, ge=1, le=100),
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_ecosystem_id),
    current_user: User = Depends(get_current_active_user)
):
    """Search for entities in the knowledge graph."""
    service = OntologyService(db, ecosystem_id)
    entities = await service.search_entities(query, entity_type, limit)
    return {"entities": entities, "count": len(entities)}


@router.get("/entities/{entity_id}", response_model=EntityResponse)
async def get_entity(
    entity_id: int,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_ecosystem_id),
    current_user: User = Depends(get_current_active_user)
):
    """Get a specific entity by ID."""
    service = OntologyService(db, ecosystem_id)
    entity = await service.get_entity(entity_id)

    if not entity:
        raise HTTPException(404, f"Entity {entity_id} not found")

    return entity


@router.post("/entities", response_model=EntityResponse)
async def create_entity(
    entity: EntityCreate,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_ecosystem_id),
    current_user: User = Depends(get_current_active_user)
):
    """Create a new entity."""
    service = OntologyService(db, ecosystem_id)

    try:
        result = await service.add_entity(
            entity_type=entity.entity_type,
            name=entity.name,
            properties=entity.properties,
            description=entity.description,
            source_type="api",
            source_id=f"user_{current_user.id}"
        )
        return result
    except ValueError as e:
        raise HTTPException(400, str(e))


@router.post("/relationships", response_model=RelationshipResponse)
async def create_relationship(
    relationship: RelationshipCreate,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_ecosystem_id),
    current_user: User = Depends(get_current_active_user)
):
    """Create a relationship between entities."""
    service = OntologyService(db, ecosystem_id)

    try:
        result = await service.add_relationship(
            source_entity_id=relationship.source_entity_id,
            target_entity_id=relationship.target_entity_id,
            relationship_type=relationship.relationship_type,
            properties=relationship.properties,
            source_type="api"
        )
        return result
    except ValueError as e:
        raise HTTPException(400, str(e))


@router.get("/graph/{entity_id}", response_model=GraphTraversalResponse)
async def traverse_graph(
    entity_id: int,
    max_hops: int = Query(2, ge=1, le=5),
    relationship_types: Optional[str] = Query(None, description="Comma-separated types"),
    direction: str = Query("both", regex="^(outgoing|incoming|both)$"),
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_ecosystem_id),
    current_user: User = Depends(get_current_active_user)
):
    """Traverse the knowledge graph from an entity."""
    service = OntologyService(db, ecosystem_id)

    rel_types = relationship_types.split(",") if relationship_types else None

    result = await service.traverse_graph(
        entity_id=entity_id,
        max_hops=max_hops,
        relationship_types=rel_types,
        direction=direction
    )

    return result


@router.get("/stats", response_model=OntologyStatsResponse)
async def get_stats(
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_ecosystem_id),
    current_user: User = Depends(get_current_active_user)
):
    """Get ontology statistics for this ecosystem."""
    service = OntologyService(db, ecosystem_id)
    return await service.get_stats()


@router.post("/terminology/resolve")
async def resolve_terminology(
    term: str,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_ecosystem_id),
    current_user: User = Depends(get_current_active_user)
):
    """Resolve ecosystem-specific terminology."""
    service = OntologyService(db, ecosystem_id)
    return await service.resolve_terminology(term)


# =============================================================================
# ADMIN ENDPOINTS
# =============================================================================

@router.get("/admin/all-stats")
async def get_platform_ontology_stats(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_superuser)
):
    """Get ontology statistics for all ecosystems (superuser only)."""
    from modules.models import Ecosystem

    ecosystems = db.query(Ecosystem).all()
    results = []

    for eco in ecosystems:
        service = OntologyService(db, eco.id)
        stats = await service.get_stats()
        results.append({
            "ecosystem_id": eco.id,
            "ecosystem_slug": eco.slug,
            **stats
        })

    return {"ecosystems": results}


@router.post("/admin/invalidate-cache/{ecosystem_id}")
async def invalidate_ontology_cache(
    ecosystem_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_superuser)
):
    """Invalidate ontology cache for an ecosystem (superuser only)."""
    service = OntologyService(db, ecosystem_id)
    service.invalidate_all_cache()
    return {"message": f"Cache invalidated for ecosystem {ecosystem_id}"}
```

### 6.2 Register Router

**File:** `runtime/api.py` - Add:

```python
from modules.api.ontology import router as ontology_router

# ... in router registration ...
app.include_router(ontology_router, prefix="/api")
```

### 6.3 Pydantic Schemas

**File:** `modules/schemas/ontology.py`

```python
"""Pydantic schemas for ontology API."""

from datetime import datetime
from typing import Optional, Any

from pydantic import BaseModel, Field


class EntityTypeSchema(BaseModel):
    name: str
    description: Optional[str] = None
    extends: Optional[str] = None
    properties: list[dict] = []


class RelationshipTypeSchema(BaseModel):
    name: str
    description: Optional[str] = None
    domain: str = "*"
    range: str = "*"


class OntologySchemaResponse(BaseModel):
    entity_types: list[EntityTypeSchema]
    relationship_types: list[RelationshipTypeSchema]
    terminology: dict[str, str] = {}
    business_rules: list[dict] = []


class EntityCreate(BaseModel):
    entity_type: str
    name: str
    properties: dict[str, Any] = {}
    description: Optional[str] = None


class EntityResponse(BaseModel):
    id: int
    ecosystem_id: int
    entity_type: str
    name: str
    canonical_name: str
    description: Optional[str] = None
    properties: dict[str, Any] = {}
    source_type: str
    source_id: Optional[str] = None
    confidence: float
    is_verified: bool
    valid_from: Optional[datetime] = None
    valid_to: Optional[datetime] = None
    created_at: Optional[datetime] = None
    is_active: bool


class EntitySearchResponse(BaseModel):
    entities: list[EntityResponse]
    count: int


class RelationshipCreate(BaseModel):
    source_entity_id: int
    target_entity_id: int
    relationship_type: str
    properties: dict[str, Any] = {}


class RelationshipResponse(BaseModel):
    id: int
    source_entity_id: int
    target_entity_id: int
    relationship_type: str
    properties: dict[str, Any] = {}
    confidence: float
    is_verified: bool
    valid_from: Optional[datetime] = None
    valid_to: Optional[datetime] = None


class GraphTraversalResponse(BaseModel):
    nodes: list[EntityResponse]
    edges: list[RelationshipResponse]
    root_id: int


class OntologyStatsResponse(BaseModel):
    ecosystem_id: int
    ontology_version: Optional[str] = None
    base_template: Optional[str] = None
    total_entities: int
    total_relationships: int
    entities_by_type: dict[str, int] = {}
    extraction_config: dict = {}
```

---

## Phase 7: Data Lifecycle & Maintenance

### 7.1 Scheduled Maintenance Tasks

The job template in Phase 5 defines three scheduled tasks:
1. **Daily Entity Extraction** - Extracts from recent conversations
2. **Weekly Ontology Audit** - Reviews health and consistency
3. **Monthly Consolidation** - Merges duplicates, archives stale data

### 7.2 Cache Warming

**File:** `modules/cache_preheater.py` - Add ontology warming:

```python
def warm_ontology_caches(db: Session) -> None:
    """Pre-load ontology schemas into Redis cache."""
    from modules.services.ontology_service import OntologyService
    from modules.models import Ecosystem

    ecosystems = db.query(Ecosystem).all()

    for eco in ecosystems:
        settings = eco.settings or {}
        if settings.get("ontology", {}).get("enabled", False):
            service = OntologyService(db, eco.id)
            # This call populates the cache
            service.get_active_ontology_sync()
            logger.info(f"Warmed ontology cache for {eco.slug}")
```

### 7.3 Archival Process

Entities become stale when:
- Not referenced in relationships for 90+ days
- Low confidence and not verified
- Superseded by newer entity (valid_to set)

The monthly consolidation job handles archival by setting `archived_at`.

### 7.4 Extraction Triggers

Extraction can be triggered by:
1. **Scheduled Jobs** - Daily extraction from conversations
2. **Post-Conversation Hook** - Real-time extraction after conversation ends
3. **Document Upload** - Extract from new documents
4. **Manual API Call** - User-initiated extraction

---

## Implementation Checklist

### Phase 1: Database
- [ ] Add models to `modules/models.py`
- [ ] Generate migration: `alembic revision --autogenerate -m "add_ontology_system"`
- [ ] Run migration: `alembic upgrade head`
- [ ] Verify tables created

### Phase 2: Seeding
- [ ] Create `imports/system/ontology_templates.yaml`
- [ ] Add ontology settings to ecosystem YAML files
- [ ] Create `modules/seed_ontology.py`
- [ ] Integrate with `modules/seed_complete_database.py`
- [ ] Test seeding

### Phase 3: Service Layer
- [ ] Create `modules/services/ontology_service.py`
- [ ] Create `modules/services/ontology_extraction_service.py`
- [ ] Add Redis cache patterns
- [ ] Test service methods

### Phase 4: MCP Server
- [ ] Add definition to `imports/system/mcp_server_definitions.yaml`
- [ ] Add instance seeding to `modules/seed_mcp_instances.py`
- [ ] Create `mcp_server/ontology_server.py`
- [ ] Add service to `docker/docker-compose.dev.yml`
- [ ] Test MCP tools

### Phase 5: Job System
- [ ] Add `ontology-manager` job to `imports/ecosystems/admin/jobs.yaml`
- [ ] Update Curator agent with ontology tools
- [ ] Test scheduled task execution

### Phase 6: API
- [ ] Create `modules/schemas/ontology.py`
- [ ] Create `modules/api/ontology.py`
- [ ] Register router in `runtime/api.py`
- [ ] Test API endpoints

### Phase 7: Lifecycle
- [ ] Add cache warming to preheater
- [ ] Verify scheduled tasks run
- [ ] Test archival process

---

## Verification Steps

1. **Schema seeding:**
   ```bash
   docker exec laborforge-dev-api-1 python -c "
   from modules.database import SessionLocal
   from modules.models import OntologyVersion
   db = SessionLocal()
   versions = db.query(OntologyVersion).filter(OntologyVersion.is_active == True).all()
   for v in versions:
       print(f'{v.ecosystem.slug}: v{v.version} ({v.base_template})')
   "
   ```

2. **MCP tools available:**
   ```bash
   curl -H "Authorization: Bearer $TOKEN" \
        -H "X-Ecosystem-ID: 1" \
        http://localhost:8000/api/mcp/tools | jq '.[] | select(.name | startswith("ontology"))'
   ```

3. **API endpoint:**
   ```bash
   curl -H "Authorization: Bearer $TOKEN" \
        -H "X-Ecosystem-ID: 2" \
        http://localhost:8000/api/ontology/stats
   ```

4. **Test entity creation:**
   ```bash
   curl -X POST -H "Authorization: Bearer $TOKEN" \
        -H "X-Ecosystem-ID: 2" \
        -H "Content-Type: application/json" \
        -d '{"entity_type": "Client", "name": "Acme Corp", "properties": {"industry": "technology"}}' \
        http://localhost:8000/api/ontology/entities
   ```
