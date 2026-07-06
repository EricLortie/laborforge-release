# Tiered RAG Collections System

## Executive Summary

Redesign the RAG/vector search system to support hierarchical content visibility with proper isolation for sensitive data while enabling platform-wide knowledge sharing.

**Goals:**
1. Platform documentation searchable by all agents
2. Private/secure content in admin ecosystem
3. Cross-ecosystem search without content duplication
4. Performance at scale (100+ ecosystems, millions of chunks)
5. Clear mental model for content creators

---

## Current State Analysis

### What Exists

```
Content Visibility:
├── access_level (Content model): inherit, none, direct_link, members, authenticated, public
├── visibility (EcosystemDocument): ecosystem, agent, public
└── federated_access (Content): none, discoverable, readable, writable
```

### Problems

1. **No Platform Tier**: Admin docs aren't searchable from brand/the-lofts
2. **Inconsistent Fields**: `access_level` vs `visibility` vs `federated_access`
3. **Underutilized Collections**: Only agent-specific collections in use
4. **No Private Tier**: Admin can't have secure internal reporting
5. **Duplicate Embeddings**: Same content would need re-embedding per ecosystem
6. **No Search Aggregation**: Can't merge results across tiers intelligently

---

## Proposed Architecture

### Tier Hierarchy

```
┌─────────────────────────────────────────────────────────────────┐
│                         PLATFORM                                │
│  Searchable by: All authenticated agents                        │
│  Content: Platform docs, shared knowledge, system guides        │
│  Collection: platform_knowledge                                 │
├─────────────────────────────────────────────────────────────────┤
│                          PUBLIC                                 │
│  Searchable by: All users + federated peers                     │
│  Content: Published articles, marketing, public docs            │
│  Collection: public_content                                     │
├─────────────────────────────────────────────────────────────────┤
│                        ECOSYSTEM                                │
│  Searchable by: Ecosystem members only                          │
│  Content: Internal docs, team knowledge, workflows              │
│  Collection: eco_{ecosystem_id}                                 │
├─────────────────────────────────────────────────────────────────┤
│                      TEAM/DEPARTMENT                            │
│  Searchable by: Team/department members                         │
│  Content: Project docs, team processes                          │
│  Collection: eco_{id}_team_{team_id}                            │
├─────────────────────────────────────────────────────────────────┤
│                          AGENT                                  │
│  Searchable by: Specific agent only                             │
│  Content: Agent's working memory, drafts, research              │
│  Collection: eco_{id}_agent_{agent_id}                          │
├─────────────────────────────────────────────────────────────────┤
│                       CONVERSATION                              │
│  Searchable by: Conversation participants                       │
│  Content: Uploaded files, conversation context                  │
│  Collection: eco_{id}_conv_{conversation_id}                    │
├─────────────────────────────────────────────────────────────────┤
│                         PRIVATE                                 │
│  Searchable by: Creator only (user or agent)                    │
│  Content: Drafts, sensitive reports, personal notes             │
│  Collection: private_{user_id} or private_agent_{agent_id}      │
└─────────────────────────────────────────────────────────────────┘
```

### Visibility Enum (Unified)

```python
class ContentVisibility(str, Enum):
    # Broadest → Narrowest
    PUBLIC = "public"           # Federated, unauthenticated access
    PLATFORM = "platform"       # All authenticated agents
    ECOSYSTEM = "ecosystem"     # Ecosystem members (default)
    TEAM = "team"               # Team/department members
    AGENT = "agent"             # Single agent
    CONVERSATION = "conversation"  # Conversation participants
    PRIVATE = "private"         # Creator only

    # Special
    INHERIT = "inherit"         # Inherit from parent (ecosystem/category)
```

### Search Resolution

When an agent searches, the system queries tiers in order and merges:

```python
async def tiered_search(
    query: str,
    agent_id: int,
    ecosystem_id: int,
    conversation_id: Optional[int] = None,
    include_tiers: List[str] = ["platform", "ecosystem", "agent"],
    top_k_per_tier: int = 5,
    total_top_k: int = 10,
) -> List[SearchResult]:
    """
    Search across authorized tiers and merge results.

    Default tiers: platform + ecosystem + agent
    Conversation context adds: conversation tier
    """
    results = []

    # 1. Platform tier (always included for authenticated agents)
    if "platform" in include_tiers:
        results.extend(await search_collection(
            "platform_knowledge", query, top_k_per_tier
        ))

    # 2. Public tier (if agent has public search enabled)
    if "public" in include_tiers and agent_has_public_search(agent_id):
        results.extend(await search_collection(
            "public_content", query, top_k_per_tier
        ))

    # 3. Ecosystem tier
    if "ecosystem" in include_tiers:
        results.extend(await search_collection(
            f"eco_{ecosystem_id}", query, top_k_per_tier
        ))

    # 4. Team tier (if agent is in teams)
    if "team" in include_tiers:
        for team_id in get_agent_teams(agent_id):
            results.extend(await search_collection(
                f"eco_{ecosystem_id}_team_{team_id}", query, top_k_per_tier // 2
            ))

    # 5. Agent tier
    if "agent" in include_tiers:
        results.extend(await search_collection(
            f"eco_{ecosystem_id}_agent_{agent_id}", query, top_k_per_tier
        ))

    # 6. Conversation tier (if in active conversation)
    if conversation_id and "conversation" in include_tiers:
        results.extend(await search_collection(
            f"eco_{ecosystem_id}_conv_{conversation_id}", query, top_k_per_tier
        ))

    # Merge and re-rank
    return merge_and_rerank(results, total_top_k)
```

---

## Database Schema Changes

### New/Modified Models

```python
# Content model changes
class Content(Base):
    # REPLACE access_level with visibility
    visibility = Column(
        String(20),
        default='ecosystem',  # Changed from 'inherit'
        nullable=False,
        index=True
    )

    # NEW: Explicit tier assignment (computed or manual)
    search_tier = Column(
        String(20),
        default='ecosystem',
        nullable=False,
        index=True
    )

    # NEW: For team-scoped content
    team_id = Column(Integer, ForeignKey("teams.id"), nullable=True, index=True)
    department_id = Column(Integer, ForeignKey("departments.id"), nullable=True, index=True)

    # NEW: Private flag (overrides visibility)
    is_private = Column(Boolean, default=False, nullable=False)
    private_owner_user_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    private_owner_agent_id = Column(Integer, ForeignKey("agents.id"), nullable=True)


# EcosystemDocument changes
class EcosystemDocument(Base):
    # REPLACE visibility with search_tier
    search_tier = Column(
        String(20),
        default='ecosystem',
        nullable=False,
        index=True
    )

    # NEW: Team/department scoping
    team_id = Column(Integer, ForeignKey("teams.id"), nullable=True)
    department_id = Column(Integer, ForeignKey("departments.id"), nullable=True)

    # NEW: Private content
    is_private = Column(Boolean, default=False, nullable=False)
    private_owner_type = Column(String(10), nullable=True)  # 'user' or 'agent'
    private_owner_id = Column(Integer, nullable=True)


# New table for tier configuration
class SearchTierConfig(Base):
    __tablename__ = "search_tier_configs"

    id = Column(Integer, primary_key=True)
    tier_name = Column(String(30), unique=True, nullable=False)
    display_name = Column(String(100), nullable=False)
    description = Column(Text)

    # Collection naming
    collection_pattern = Column(String(100), nullable=False)
    # e.g., "platform_knowledge", "eco_{ecosystem_id}", "eco_{ecosystem_id}_agent_{agent_id}"

    # Search behavior
    default_top_k = Column(Integer, default=5)
    similarity_threshold = Column(Float, default=0.5)
    include_in_default_search = Column(Boolean, default=True)

    # Access control
    requires_authentication = Column(Boolean, default=True)
    requires_ecosystem_membership = Column(Boolean, default=False)
    requires_team_membership = Column(Boolean, default=False)

    # Ordering in search aggregation
    priority = Column(Integer, default=100)  # Lower = searched first

    created_at = Column(DateTime, default=utc_now)
    updated_at = Column(DateTime, default=utc_now, onupdate=utc_now)
```

### Migration Strategy

```python
# Alembic migration
def upgrade():
    # 1. Add new columns
    op.add_column('content', sa.Column('search_tier', sa.String(20), default='ecosystem'))
    op.add_column('content', sa.Column('team_id', sa.Integer, sa.ForeignKey('teams.id')))
    op.add_column('content', sa.Column('is_private', sa.Boolean, default=False))

    # 2. Create indexes
    op.create_index('ix_content_search_tier', 'content', ['search_tier'])
    op.create_index('ix_content_team_id', 'content', ['team_id'])

    # 3. Migrate existing data
    # access_level='public' → search_tier='public'
    # access_level='inherit' → search_tier='ecosystem'
    # etc.

    # 4. Create SearchTierConfig table and seed defaults

    # 5. Drop deprecated columns (in later migration after validation)
    # op.drop_column('content', 'access_level')
```

---

## Collection Management

### Collection Lifecycle

```python
class TieredCollectionManager:
    """Manages vector collections across tiers."""

    # Singleton collections (created at platform startup)
    GLOBAL_COLLECTIONS = {
        "platform_knowledge": {
            "description": "Platform-wide documentation searchable by all agents",
            "auto_create": True,
        },
        "public_content": {
            "description": "Publicly searchable content including federation",
            "auto_create": True,
        },
    }

    async def ensure_collection_exists(
        self,
        tier: str,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
        team_id: Optional[int] = None,
        conversation_id: Optional[int] = None,
    ) -> str:
        """Get or create collection for the given scope."""

        collection_name = self._resolve_collection_name(
            tier, ecosystem_id, agent_id, team_id, conversation_id
        )

        # Check if exists in DB
        existing = self.db.query(EcosystemVectorCollection).filter_by(
            collection_name=collection_name
        ).first()

        if not existing:
            # Create in vector DB and register in postgres
            await self._create_collection(collection_name, tier)

        return collection_name

    def _resolve_collection_name(self, tier: str, **kwargs) -> str:
        patterns = {
            "platform": "platform_knowledge",
            "public": "public_content",
            "ecosystem": f"eco_{kwargs['ecosystem_id']}",
            "team": f"eco_{kwargs['ecosystem_id']}_team_{kwargs['team_id']}",
            "agent": f"eco_{kwargs['ecosystem_id']}_agent_{kwargs['agent_id']}",
            "conversation": f"eco_{kwargs['ecosystem_id']}_conv_{kwargs['conversation_id']}",
            "private": f"private_{kwargs.get('user_id') or f'agent_{kwargs.get('agent_id')}'}",
        }
        return patterns[tier]
```

### Collection Cleanup

```python
# Celery task for stale collection cleanup
@celery_app.task
def cleanup_stale_collections():
    """Remove collections for deleted conversations, agents, etc."""

    # Conversation collections older than 30 days with no activity
    stale_conv_collections = db.query(EcosystemVectorCollection).filter(
        EcosystemVectorCollection.collection_name.like("eco_%_conv_%"),
        EcosystemVectorCollection.updated_at < (utc_now() - timedelta(days=30)),
    ).all()

    for collection in stale_conv_collections:
        # Check if conversation still exists and is active
        conv_id = extract_conv_id(collection.collection_name)
        if not conversation_is_active(conv_id):
            delete_collection(collection)
```

---

## Search Aggregation

### Merge Strategy

```python
class TieredSearchAggregator:
    """Aggregates results from multiple collection tiers."""

    async def search(
        self,
        query: str,
        context: SearchContext,
        config: TieredSearchConfig,
    ) -> AggregatedSearchResults:

        # 1. Determine which tiers to search
        tiers = self._resolve_authorized_tiers(context)

        # 2. Search tiers in parallel (with priority ordering)
        tier_results = await asyncio.gather(*[
            self._search_tier(tier, query, config.top_k_per_tier)
            for tier in tiers
        ])

        # 3. Flatten results with tier metadata
        all_results = []
        for tier, results in zip(tiers, tier_results):
            for result in results:
                result.source_tier = tier
                result.tier_priority = TIER_PRIORITIES[tier]
                all_results.append(result)

        # 4. Merge and re-rank
        merged = self._merge_results(all_results, config)

        # 5. Apply diversity (don't let one tier dominate)
        if config.enforce_tier_diversity:
            merged = self._enforce_diversity(merged, config.max_per_tier)

        return AggregatedSearchResults(
            results=merged[:config.total_top_k],
            tiers_searched=tiers,
            tier_result_counts={t: len(r) for t, r in zip(tiers, tier_results)},
        )

    def _merge_results(
        self,
        results: List[SearchResult],
        config: TieredSearchConfig
    ) -> List[SearchResult]:
        """Merge results using RRF or weighted scoring."""

        if config.merge_strategy == "rrf":
            # Reciprocal Rank Fusion
            return self._rrf_merge(results, k=60)

        elif config.merge_strategy == "weighted":
            # Weighted by tier priority + similarity
            for r in results:
                tier_weight = TIER_WEIGHTS.get(r.source_tier, 1.0)
                r.final_score = r.similarity * tier_weight
            return sorted(results, key=lambda r: r.final_score, reverse=True)

        elif config.merge_strategy == "interleave":
            # Round-robin from each tier
            return self._interleave_merge(results)
```

### Tier Weights

```python
# Default tier weights for result ranking
TIER_WEIGHTS = {
    "conversation": 1.5,   # Current context is most relevant
    "agent": 1.3,          # Agent's own knowledge
    "team": 1.1,           # Team knowledge
    "ecosystem": 1.0,      # Ecosystem baseline
    "platform": 0.9,       # Platform docs (good but generic)
    "public": 0.7,         # Public content (less specific)
}

TIER_PRIORITIES = {
    "conversation": 1,
    "agent": 2,
    "team": 3,
    "ecosystem": 4,
    "platform": 5,
    "public": 6,
}
```

---

## Admin Private Content

### Secure Reporting Use Case

Admin ecosystem needs private content for:
- Security audit reports
- Incident investigations
- Financial/billing data
- HR-related content
- Compliance documentation

### Implementation

```python
# Content creation with private flag
async def create_private_content(
    ecosystem_id: int,
    filename: str,
    content: bytes,
    owner_agent_id: int,
    allowed_agents: Optional[List[int]] = None,
) -> Content:
    """Create private content visible only to owner (and optionally shared agents)."""

    content = Content(
        ecosystem_id=ecosystem_id,
        filename=filename,
        visibility="private",
        search_tier="private",
        is_private=True,
        private_owner_agent_id=owner_agent_id,
    )

    if allowed_agents:
        # Create sharing records
        for agent_id in allowed_agents:
            sharing = ContentSharing(
                content_id=content.id,
                shared_with_agent_id=agent_id,
                permission_level="read",
            )
            db.add(sharing)

    # Index in private collection
    await index_to_collection(
        content,
        collection_name=f"private_agent_{owner_agent_id}"
    )

    return content


# Search respects privacy
async def search_with_privacy(
    query: str,
    agent_id: int,
    ecosystem_id: int,
) -> List[SearchResult]:
    """Search including private content owned by or shared with agent."""

    results = await tiered_search(query, agent_id, ecosystem_id)

    # Also search agent's private collection
    private_results = await search_collection(
        f"private_agent_{agent_id}",
        query,
        top_k=3
    )

    # And shared private content
    shared_content_ids = get_content_shared_with_agent(agent_id)
    # (filter results to include shared items)

    return merge_and_rerank(results + private_results)
```

### Content Sharing Model

```python
class ContentSharing(Base):
    """Tracks explicit content sharing between agents/users."""

    __tablename__ = "content_sharings"

    id = Column(Integer, primary_key=True)
    content_id = Column(Integer, ForeignKey("content.id"), nullable=False, index=True)

    # Who it's shared with (one of these)
    shared_with_user_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    shared_with_agent_id = Column(Integer, ForeignKey("agents.id"), nullable=True)
    shared_with_team_id = Column(Integer, ForeignKey("teams.id"), nullable=True)
    shared_with_ecosystem_id = Column(Integer, ForeignKey("ecosystems.id"), nullable=True)

    # Permission level
    permission_level = Column(String(20), default="read")  # read, comment, edit

    # Sharing metadata
    shared_by_user_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    shared_by_agent_id = Column(Integer, ForeignKey("agents.id"), nullable=True)
    shared_at = Column(DateTime, default=utc_now)
    expires_at = Column(DateTime, nullable=True)

    # Audit
    access_count = Column(Integer, default=0)
    last_accessed_at = Column(DateTime, nullable=True)
```

---

## Performance Optimizations

### 1. Collection Caching

```python
# Cache collection metadata to avoid DB lookups
COLLECTION_CACHE = TTLCache(maxsize=1000, ttl=300)  # 5 min TTL

async def get_collection_for_search(collection_name: str) -> CollectionInfo:
    if collection_name in COLLECTION_CACHE:
        return COLLECTION_CACHE[collection_name]

    info = await load_collection_info(collection_name)
    COLLECTION_CACHE[collection_name] = info
    return info
```

### 2. Parallel Tier Search

```python
# Search all authorized tiers concurrently
async def parallel_tier_search(
    query: str,
    tiers: List[str],
    collections: Dict[str, str],
) -> Dict[str, List[SearchResult]]:

    async with asyncio.TaskGroup() as tg:
        tasks = {
            tier: tg.create_task(
                search_collection(collections[tier], query)
            )
            for tier in tiers
        }

    return {tier: task.result() for tier, task in tasks.items()}
```

### 3. Embedding Reuse

```python
# Single embedding for query, reused across collections
async def search_with_shared_embedding(
    query: str,
    collections: List[str],
) -> Dict[str, List[SearchResult]]:

    # Generate embedding once
    query_embedding = await generate_embedding(query)

    # Search all collections with same embedding
    results = {}
    for collection in collections:
        results[collection] = await search_by_embedding(
            collection, query_embedding
        )

    return results
```

### 4. Tiered Caching

```python
# Cache search results by tier (different TTLs)
TIER_CACHE_CONFIG = {
    "platform": {"ttl": 3600},     # Platform docs change rarely
    "public": {"ttl": 1800},       # Public content moderately stable
    "ecosystem": {"ttl": 600},     # Ecosystem content changes more
    "agent": {"ttl": 300},         # Agent content may change often
    "conversation": {"ttl": 60},   # Conversation context is ephemeral
}
```

### 5. Lazy Collection Creation

```python
# Don't create collections until first document
async def ensure_collection_on_index(
    content: Content,
    search_tier: str,
) -> str:
    """Create collection lazily when first document is indexed."""

    collection_name = resolve_collection_name(search_tier, content)

    # Check if collection exists
    if not await collection_exists(collection_name):
        # Create with appropriate settings for tier
        tier_config = TIER_CONFIGS[search_tier]
        await create_collection(
            collection_name,
            embedding_dimension=tier_config.dimension,
            distance_metric=tier_config.distance_metric,
        )

    return collection_name
```

---

## Additional RAG Enhancements

### 1. Contextual Embeddings (Partially Implemented)

Embed chunks with document context for better semantic matching:

```python
async def create_contextual_embedding(
    chunk: str,
    document_context: str,
    chunk_position: str,  # "beginning", "middle", "end"
) -> List[float]:
    """Create embedding with document context prepended."""

    context_prefix = f"""
    Document: {document_context[:500]}
    Section position: {chunk_position}
    Content:
    """

    contextualized_chunk = context_prefix + chunk
    return await generate_embedding(contextualized_chunk)
```

### 2. Parent Document Retrieval

Store parent document summaries for context expansion:

```python
class DocumentHierarchy:
    """Hierarchical document structure for retrieval."""

    async def retrieve_with_parents(
        self,
        chunk_ids: List[str],
    ) -> List[EnrichedChunk]:
        """Retrieve chunks with parent section/document context."""

        enriched = []
        for chunk_id in chunk_ids:
            chunk = await get_chunk(chunk_id)

            # Get parent section (if hierarchical chunking was used)
            parent_section = await get_parent_section(chunk.parent_chunk_id)

            # Get document summary
            doc_summary = await get_document_summary(chunk.document_id)

            enriched.append(EnrichedChunk(
                chunk=chunk,
                parent_section=parent_section,
                document_summary=doc_summary,
            ))

        return enriched
```

### 3. Query Understanding

Route queries to appropriate tiers automatically:

```python
class QueryRouter:
    """Route queries to optimal tiers based on intent."""

    PLATFORM_KEYWORDS = ["job", "jobs", "how do", "what is", "platform", "system"]
    PERSONAL_KEYWORDS = ["my", "mine", "i wrote", "i created"]

    async def classify_query(self, query: str) -> QueryClassification:
        """Classify query to determine optimal search tiers."""

        query_lower = query.lower()

        # Check for platform documentation queries
        if any(kw in query_lower for kw in self.PLATFORM_KEYWORDS):
            return QueryClassification(
                primary_tier="platform",
                secondary_tiers=["ecosystem"],
                confidence=0.8
            )

        # Check for personal content queries
        if any(kw in query_lower for kw in self.PERSONAL_KEYWORDS):
            return QueryClassification(
                primary_tier="agent",
                secondary_tiers=["conversation", "ecosystem"],
                confidence=0.85
            )

        # Default: ecosystem-focused
        return QueryClassification(
            primary_tier="ecosystem",
            secondary_tiers=["platform", "agent"],
            confidence=0.6
        )
```

### 4. Freshness Scoring

Weight results by recency:

```python
def calculate_freshness_score(
    created_at: datetime,
    updated_at: datetime,
    decay_days: int = 90,
) -> float:
    """Calculate freshness score (1.0 = brand new, 0.5 = decay_days old)."""

    age_days = (utc_now() - updated_at).days

    # Exponential decay
    freshness = math.exp(-age_days / decay_days)

    return max(0.1, min(1.0, freshness))


def apply_freshness_boost(
    results: List[SearchResult],
    freshness_weight: float = 0.2,
) -> List[SearchResult]:
    """Boost results by freshness."""

    for result in results:
        freshness = calculate_freshness_score(
            result.created_at, result.updated_at
        )
        # Blend similarity with freshness
        result.final_score = (
            result.similarity * (1 - freshness_weight) +
            freshness * freshness_weight
        )

    return sorted(results, key=lambda r: r.final_score, reverse=True)
```

### 5. Citation Tracking

Track which chunks agents actually use:

```python
class CitationTracker:
    """Track chunk usage for relevance feedback."""

    async def record_citation(
        self,
        chunk_id: str,
        conversation_id: int,
        agent_id: int,
        usage_type: str,  # "quoted", "paraphrased", "referenced"
    ):
        """Record that an agent used a chunk in their response."""

        citation = ChunkCitation(
            chunk_id=chunk_id,
            conversation_id=conversation_id,
            agent_id=agent_id,
            usage_type=usage_type,
            cited_at=utc_now(),
        )
        self.db.add(citation)

        # Update chunk quality score
        await self._update_chunk_quality(chunk_id)

    async def _update_chunk_quality(self, chunk_id: str):
        """Boost chunk quality based on citation frequency."""

        citation_count = await get_citation_count(chunk_id)

        # More citations = higher quality (logarithmic)
        quality_boost = math.log(1 + citation_count) / 10

        await update_chunk_metadata(
            chunk_id,
            {"citation_count": citation_count, "quality_boost": quality_boost}
        )
```

### 6. Agent Personalization

Learn agent preferences over time:

```python
class AgentSearchPersonalization:
    """Personalize search results based on agent history."""

    async def get_agent_preferences(self, agent_id: int) -> AgentPreferences:
        """Load agent's search preferences from history."""

        # Analyze past citations
        cited_chunks = await get_agent_citations(agent_id, limit=100)

        # Extract patterns
        preferred_categories = Counter(c.category for c in cited_chunks)
        preferred_authors = Counter(c.author_agent_id for c in cited_chunks)
        avg_chunk_length = mean(c.token_count for c in cited_chunks)

        return AgentPreferences(
            category_weights=preferred_categories,
            author_weights=preferred_authors,
            preferred_chunk_length=avg_chunk_length,
        )

    async def personalize_results(
        self,
        results: List[SearchResult],
        agent_id: int,
    ) -> List[SearchResult]:
        """Boost results matching agent preferences."""

        prefs = await self.get_agent_preferences(agent_id)

        for result in results:
            boost = 1.0

            # Category preference boost
            if result.category in prefs.category_weights:
                boost *= 1.0 + (prefs.category_weights[result.category] / 100)

            # Author preference boost
            if result.author_agent_id in prefs.author_weights:
                boost *= 1.1

            result.personalization_boost = boost
            result.final_score *= boost

        return sorted(results, key=lambda r: r.final_score, reverse=True)
```

---

## Implementation Phases

### Phase 1: Schema & Migration (Week 1)

1. Add `search_tier`, `is_private`, `team_id` columns to Content/EcosystemDocument
2. Create `SearchTierConfig` table
3. Create `ContentSharing` table
4. Migrate existing `access_level` → `search_tier`
5. Create indexes

### Phase 2: Collection Management (Week 2)

1. Implement `TieredCollectionManager`
2. Create platform_knowledge and public_content collections
3. Migrate existing ecosystem collections to new naming
4. Implement lazy collection creation

### Phase 3: Search Aggregation (Week 3)

1. Implement `TieredSearchAggregator`
2. Add tier weights and priorities
3. Implement parallel search
4. Add result diversity enforcement

### Phase 4: MCP Tools (Week 4)

1. Update `rag_search_content` to use tiered search
2. Add `rag_search_private` for private content
3. Add `share_content` tool for agents
4. Add tier selection parameters

### Phase 5: Admin Private Content (Week 5)

1. Implement private content creation
2. Implement content sharing
3. Add access control to search
4. Create admin-specific secure reporting tools

### Phase 6: Optimizations (Week 6)

1. Add collection caching
2. Implement embedding reuse
3. Add tiered result caching
4. Performance testing and tuning

### Phase 7: RAG Enhancements (Weeks 7-8)

1. Implement contextual embeddings
2. Add parent document retrieval
3. Add query routing
4. Add freshness scoring
5. Implement citation tracking
6. Add agent personalization

---

## Verification Checklist

### After Each Phase

- [ ] All existing content remains searchable
- [ ] No increase in search latency
- [ ] Migration is reversible
- [ ] Tests pass for new functionality
- [ ] MCP tools work correctly

### Final Verification

- [ ] Platform docs searchable from all ecosystems
- [ ] Private content only visible to owners/shared
- [ ] Team content only visible to team members
- [ ] Search aggregation returns diverse results
- [ ] Performance metrics within targets
- [ ] Citation tracking operational
- [ ] Admin secure reporting functional

---

## Configuration

### Environment Variables

```bash
# Tier search defaults
RAG_DEFAULT_TIERS=platform,ecosystem,agent
RAG_TOP_K_PER_TIER=5
RAG_TOTAL_TOP_K=10
RAG_MERGE_STRATEGY=rrf  # rrf, weighted, interleave

# Collection settings
RAG_PLATFORM_COLLECTION=platform_knowledge
RAG_PUBLIC_COLLECTION=public_content

# Caching
RAG_CACHE_PLATFORM_TTL=3600
RAG_CACHE_ECOSYSTEM_TTL=600

# Performance
RAG_MAX_PARALLEL_TIERS=6
RAG_EMBEDDING_BATCH_SIZE=100
```

### Ecosystem Settings

```yaml
# ecosystem.yaml
settings:
  rag_config:
    default_search_tiers: ["platform", "ecosystem"]
    include_public: false
    include_team_content: true
    personalization_enabled: true
    freshness_weight: 0.2
```

---

## Summary

This plan introduces a 7-tier content visibility system:

| Tier | Scope | Use Case |
|------|-------|----------|
| **Platform** | All agents | Platform documentation |
| **Public** | Unauthenticated + federation | Marketing, published content |
| **Ecosystem** | Ecosystem members | Team knowledge |
| **Team** | Team/department members | Project docs |
| **Agent** | Single agent | Working memory |
| **Conversation** | Participants | Uploaded files |
| **Private** | Creator only | Secure reports |

Key innovations:
- Unified visibility enum
- Parallel tier search with smart aggregation
- Admin private content with sharing
- Performance optimizations
- RAG enhancements (contextual embeddings, personalization, citations)

Total estimated effort: 8 weeks for full implementation.
