# Agents API Module

## Overview

The `modules/api/agents.py` module provides comprehensive CRUD operations for managing AI agents within the LaborForge platform. It handles agent creation, configuration, lifecycle management, and ecosystem-based access control for AI agents.

## Purpose

This module handles:
- Agent CRUD operations (Create, Read, Update, Delete)
- Agent configuration and tool management
- Ecosystem-based agent access control
- System agent distribution across ecosystems
- Agent tool configuration and management
- Performance monitoring and logging

## ⚠️ IMPORTANT: Current Technology Context (2025)

**For AI Agents Working With This Codebase:**

It is currently **2025**, and many AI training datasets are significantly behind the current versions of technologies used in this project. When working with this codebase:

### Use Internet Search and Documentation Tools
- **Internet search is often necessary** for current API documentation and breaking changes
- **Use Context7 (`context7` MCP tool)** to read up-to-date official documentation when available
- Training data from 2021-2023 may not reflect current API patterns, especially for:
  - LangChain/LangGraph (heavily evolved)
  - FastAPI/Pydantic v2 (major breaking changes)
  - LiteLLM (rapid iteration)
  - Anthropic/OpenAI APIs (new features and deprecations)

### Current Technology Stack Versions (as of project state)

**Core Framework:**
- Python: `>=3.11,<3.13`
- FastAPI: `^0.115.0`
- Uvicorn: `^0.30.0` (with standard extras)
- Pydantic: `^2.5.0` (v2 - major breaking changes from v1)
- SQLAlchemy: `^2.0.23`

**LLM & AI Libraries:**
- OpenAI: `^1.100.0`
- Anthropic: `^0.64.0`
- LangChain: `^0.3.27`
- LangChain-OpenAI: `^0.3.30`
- LangChain-Anthropic: `^0.3.19`
- LangChain-Ollama: `^0.3.6`
- LangChain-Google-GenAI: `2.1.9`
- LangChain-Core: `^0.3.74`
- LangChain-Community: `^0.3.27`
- LangGraph: `^0.6.6`
- LangGraph-Supervisor: `^0.0.29`
- LiteLLM: `^1.76.2`
- LangChain-LiteLLM: `^0.1.10`
- Google-GenAI: `^1.31.0`
- HuggingFace Hub: `>=0.33.4`
- Tiktoken: `^0.7.0`

**Model Context Protocol:**
- MCP: `^1.0.0` (agent-driven infrastructure)

**Database & Vector:**
- PostgreSQL with pgvector: `^0.2.4`
- Alembic: `^1.12.1`
- Psycopg2-binary: `^2.9.0`
- ChromaDB: `^0.4.18` (optional, vector-db group)
- Qdrant-Client: `^1.7.0`
- Pinecone-Client: `^2.2.4`
- Weaviate-Client: `^3.25.3`
- PyMilvus: `^2.3.4`

**Storage Providers:**
- Boto3 (AWS S3): `^1.34.0`
- MinIO: `^7.2.0`
- Azure-Storage-Blob: `^12.19.0`
- Google-Cloud-Storage: `^2.10.0`

**Authentication & Security:**
- FastAPI-Users: `^12.0.0`
- Python-Jose: `^3.3.0` (with cryptography)
- Passlib: `^1.7.4` (with bcrypt)
- PyJWT: `^2.8.0`

**Key Breaking Changes to Be Aware Of:**
1. **Pydantic v2**: `regex=` → `pattern=`, `orm_mode` → `from_attributes`, Config classes changed
2. **LangChain 0.3.x**: Major API restructuring, imports moved to separate packages
3. **LangGraph 0.6.x**: New state management and checkpointing APIs
4. **FastAPI 0.115+**: Async context manager changes, dependency injection updates

**When in doubt**: Search for current documentation or use Context7 to read official docs rather than relying on potentially outdated training data.

---

## TL;DR (Quick Start)

**⚠️ MVP Context**: This is an active proof-of-concept for "vibe coding" AI agent workflows with no production users yet. Features are under active development.

### What This Module Does
- **CRUD Operations** for AI agents (Create, Read, Update, Delete)
- **Multi-tenant isolation** via ecosystem-scoped access control
- **System agent distribution** - admin ecosystem agents cascade to all others
- **Dynamic configuration** - no hardcoded models/providers, user-configurable prompts

### Key Patterns You Need to Know

**Access Control**:
```
X-Ecosystem-ID header required → Check user membership → Query agents
Regular users see: Own ecosystem + system agents (except "Admin Agent")
Superusers see: All ecosystems
```

**Agent Execution Flow** (Simplified):
```
Agent CRUD (this module) → Provider Factory → LangGraph Runtime → Streaming Response
```

**Critical Rules**:
- ❌ Never hardcode models, providers, or API keys
- ✅ Always use dynamic config from ecosystem settings
- ✅ System prompts are user-configurable (not hardcoded)
- ✅ Tools loaded from registry (config/tools/)

### Critical Files to Know

| Purpose | File | What It Does |
|---------|------|-------------|
| **API Endpoints** | `modules/api/agents.py` | This file - CRUD operations |
| **Quick Reference** | `.cursor/rules/agents-api.mdc` | Fast lookup for common patterns |
| **Data Model** | `modules/models.py` | Agent table schema & relationships |
| **LLM Creation** | `modules/providers/factory.py` | Dynamic provider/model instantiation |
| **Execution Runtime** | `modules/conversations/graph_factory.py` | LangGraph graph builder |
| **Tool Loading** | `config/tools/example_tool_registry.yaml` | Tool definitions (partially implemented) |

### Quick Examples

**Create Agent**:
```python
POST /agents
Headers: X-Ecosystem-ID: 1
Body: {name, instructions, model, provider, tools, memory_scope}
→ Returns: AgentRead with auto-generated slug
```

**List Agents**:
```python
GET /agents
Headers: X-Ecosystem-ID: 1
→ Returns: Ecosystem agents + system agents from admin
```

**Agent Execution** (happens downstream in `/api/chat`):
```python
1. Lookup agent from DB (this module)
2. Create LLM client (provider factory)
3. Build LangGraph (graph_factory.py) 
4. Execute with tools & memory
5. Stream response
```

### Current Implementation Status

✅ **Complete**:
- Agent CRUD operations
- Multi-tenant access control
- System agent distribution pattern
- Ecosystem isolation
- LangGraph execution runtime
- Provider factory integration

🚧 **Partially Implemented**:
- Tool registry (some tools still hardcoded)
- Agent versioning (planned, not yet implemented)
- Performance caching (Redis layer exists but not fully utilized)

❌ **Not Yet Implemented**:
- Agent marketplace/sharing (Phase 1 privacy features now available, but UI not connected)
- A/B testing for agent configs
- Automated agent optimization
- Agent collaboration workflows

### For More Details

- **This file**: Comprehensive API documentation (continue reading below)
- **Quick reference**: `.cursor/rules/agents-api.mdc` - Common patterns in 100 lines
- **LangGraph runtime**: `docs/features/LANGGRAPH_IMPLEMENTATION.md` - Execution architecture
- **Phase 1 Privacy**: `docs/architecture/privacy/` - Public discovery, forking, reviews (backend complete, UI partial)
- **Change tracking**: The main changelog is archived; document changes in relevant feature/architecture docs instead.

---

## 🎨 UI/UX Design Philosophy & Component Library

**⚠️ CRITICAL FOR AI AGENTS WORKING ON FRONTEND:**

LaborForge follows a **strict UI/UX design philosophy** optimized for accessibility, efficiency, and cross-platform usability.

### Design Philosophy: POS System on Web, Native App on Mobile

**Desktop Experience** (≥ 900px):
- 💼 **POS System Efficiency** (Square Register, Toast POS, Clover Station)
- Large, square action buttons with clear visual hierarchy
- High-contrast, scannable layouts
- Keyboard shortcuts everywhere
- Fast workflows (2-3 clicks maximum)
- Grid-based layouts with fixed sidebars
- Monospace font for technical data (IDs, model names, codes)

**Mobile Experience** (< 900px):
- 🤳 **Native App Feel** (iOS/Android patterns)
- Bottom navigation (thumb-friendly)
- Full-screen modals with rounded corners
- Large touch targets (48px minimum, 56px recommended for VR)
- Card-based layouts with clear hierarchy
- Pull-to-refresh patterns
- Gesture-based interactions

### Reusable Component Library

**ALWAYS USE** the reusable component libraries when working with UI elements:

#### 1. Card Component Library (`frontend/src/components/card/`)

**Purpose**: Consistent, accessible card layouts throughout the application

**Components**:

| Component | Use Case | Example |
|-----------|----------|---------|
| **CardHeader** | Header with badges/indicators | Agent type, status chips |
| **CardSection** | Content section wrapper | Consistent spacing |
| **CardTextField** | Label + value display | Model, Provider fields |
| **CardDescription** | Multi-line text with clamping | Agent persona, descriptions |
| **CardChipList** | Chip arrays with overflow | Tools, tags, categories |
| **CardMetricRow** | Horizontal stats | Confidence, Memory, counts |

**Usage Example**:
```tsx
import { 
  CardHeader, 
  CardSection, 
  CardTextField, 
  CardDescription, 
  CardChipList, 
  CardMetricRow 
} from '../components/card';

<Card>
  <MuiCardContent>
    {/* Header with badges */}
    <CardHeader
      leftBadges={[{ label: 'System', color: 'primary', variant: 'outlined' }]}
      rightBadges={[{ label: 'Enabled', color: 'success', icon: <CheckIcon /> }]}
    />
    
    {/* Title */}
    <Typography variant="h6">Agent Name</Typography>
    
    {/* Description */}
    <CardSection mb={2}>
      <CardDescription lines={3}>
        Agent description text here...
      </CardDescription>
    </CardSection>
    
    {/* Technical fields */}
    <CardSection mb={2}>
      <CardTextField label="Model" value="gpt-oss-120b" monospace />
      <CardTextField label="Provider" value="openrouter" monospace />
    </CardSection>
    
    {/* Tool list */}
    <CardSection mb={2}>
      <CardChipList 
        label="Tools" 
        items={['tavily_search_tool', 'browser_tool']} 
        maxVisible={3} 
        showCount 
      />
    </CardSection>
    
    {/* Metrics */}
    <CardMetricRow
      metrics={[
        { label: 'Confidence', value: '95%', monospace: true },
        { label: 'Memory', value: 'Session', valueTransform: 'capitalize' }
      ]}
    />
  </MuiCardContent>
</Card>
```

**✅ DO**:
- Use `CardHeader` for all card headers (replaces inline Box layouts)
- Use `CardTextField` for label+value pairs (replaces inline Typography)
- Use `CardDescription` for multi-line text (replaces inline Typography with WebKitLineClamp)
- Use `CardChipList` for chip arrays (replaces inline Chip loops)
- Use `CardMetricRow` for horizontal stats (replaces inline flex layouts)
- Use `monospace` prop for technical data (models, IDs, codes)
- Use `showCount` prop for chip lists to show "(N)" in label

**❌ DON'T**:
- Don't create inline Box layouts for headers (use CardHeader)
- Don't hardcode WebKitLineClamp styling (use CardDescription)
- Don't manually handle chip overflow logic (use CardChipList)
- Don't use regular font for technical data (use monospace)
- Don't create custom metric layouts (use CardMetricRow)

#### 2. Button Component Library (`frontend/src/components/CardButtonLayout.tsx`)

**Purpose**: Consistent, touch-friendly button layouts for card actions

**Usage**:
```tsx
import { CardButtonLayout } from '../components/CardButtonLayout';

<CardActions>
  <CardButtonLayout
    squareButtons={true}
    spacing={1}
    buttons={[
      {
        label: 'Chat',
        icon: <ChatIcon />,
        onClick: handleChat,
        variant: 'contained',
        color: 'primary'
      },
      {
        label: 'View',
        icon: <ViewIcon />,
        onClick: handleView,
        variant: 'outlined'
      },
      {
        label: 'Delete',
        icon: <DeleteIcon />,
        onClick: handleDelete,
        variant: 'outlined',
        color: 'error'
      }
    ]}
  />
</CardActions>
```

**Button Sizing**:
- Regular buttons (2×2 grid): 48px × 48px squares (icon-over-text)
- Bottom spanning button (5th): 36px height (icon-beside-text)
- All buttons: 48px minimum touch target for accessibility
- Icons: 18px for square buttons, 20px for horizontal buttons

### When to Create New Reusable Components

**CONSIDER creating a new reusable component when:**

1. ✅ **Pattern repeats 3+ times** across different files
2. ✅ **Complex styling logic** that would be hard to maintain inline
3. ✅ **Accessibility requirements** that need consistent implementation
4. ✅ **Responsive behavior** that varies by breakpoint
5. ✅ **Touch-friendly sizing** that needs to be consistent

**Example patterns to extract**:
- Status indicators (colored dots + text)
- Metric cards (icon + number + label)
- Tag clouds with overflow
- Avatar groups with "+N" indicator
- Collapsible sections
- Loading skeletons
- Empty states
- Error boundaries

**Follow the same pattern**:
1. Create in appropriate directory (e.g., `frontend/src/components/`)
2. Export from `index.ts` for clean imports
3. Provide comprehensive TypeScript types
4. Document with JSDoc comments and usage examples
5. Implement accessibility (ARIA labels, keyboard navigation)
6. Support theming (sx prop, MUI theme colors)
7. Use consistent naming (e.g., `Card*` for card-related components)

### Design Specifications (MUST FOLLOW)

**Touch Target Sizes**:
- ✅ Minimum: 48px × 48px (mobile)
- ✅ Recommended: 56px × 56px (VR)
- ❌ Never use buttons smaller than 44px

**Spacing**:
- ✅ Between buttons: 8px (`theme.spacing(1)`)
- ✅ Card padding: 16px (`theme.spacing(2)`)
- ✅ Section margins: 16px (`mb: 2`)

**Typography**:
- ✅ Labels: `variant="caption"` (12px), weight 400
- ✅ Values: `variant="body2"` (14px), weight 500
- ✅ Technical data: `fontFamily: 'monospace'`, `fontSize: '0.8rem'`
- ✅ Button text: `variant="caption"` (12px), weight 600

**Icons**:
- ✅ Card content icons: 18-20px
- ✅ Button icons: 18px (square), 20px (horizontal)
- ✅ Status indicators: 16px

**Colors**:
- ✅ Use theme colors: `color="primary"`, `bgcolor="grey.50"`
- ✅ Status colors: success (green), error (red), warning (yellow), info (blue)
- ✅ High contrast for readability

### Key Principles

**Simple and Clear Functionality**:
- ✅ **One purpose per component** - don't create Swiss Army knife components
- ✅ **Predictable behavior** - users should know what will happen
- ✅ **Minimal clicks** - 2-3 clicks maximum for any workflow
- ✅ **Immediate feedback** - loading states, success/error indicators
- ✅ **Consistent patterns** - same action looks the same everywhere

**Accessibility First**:
- ✅ **Keyboard navigation** - all actions accessible via keyboard
- ✅ **Screen reader support** - ARIA labels where needed
- ✅ **Touch-friendly** - 48px minimum, 56px for VR
- ✅ **High contrast** - readable in all lighting conditions
- ✅ **Error prevention** - confirmations for destructive actions

**Reusability Over Customization**:
- ✅ **Use existing components** - don't reinvent the wheel
- ✅ **Compose, don't copy** - combine components, don't duplicate
- ✅ **Props for variations** - use props, not new components
- ✅ **Extract when repeating** - 3+ uses = new component

### Related Documentation

- **UI/UX Roadmap**: `docs/features/UI_UX_IMPROVEMENTS_MOBILE_VR.md`
- **AGENTS.md**: Project root (this design philosophy section)
- **Frontend Architecture**: `.cursor/rules/frontend-architecture.mdc`

---

## Dynamic Provider Systems

**The Multi-Tenant Autonomous AI Ecosystem** - LaborForge implements a sophisticated provider architecture that enables complete multi-tenancy, ecosystem isolation, and plug-and-play extensibility across all major infrastructure components.

### Overview: Provider-Based Architecture

Every major infrastructure component follows the **same architectural pattern**:
1. **Abstract Base Class** defines the interface
2. **Factory with Graceful Dependencies** handles instantiation and optional package detection
3. **Multiple Implementations** (one always available, others optional)
4. **Unified Service Layer** wraps factory with ecosystem context
5. **Database Model** stores ecosystem-scoped configuration with encrypted credentials
6. **API Endpoints** for full CRUD + provider-specific actions (test, stats, health)
7. **UI Management** through Settings page tabs

**This pattern enables**:
- ✅ Complete multi-tenant isolation (each ecosystem has independent configs)
- ✅ Zero-downtime provider switching
- ✅ Mixed provider deployments (Ecosystem A uses SendGrid, Ecosystem B uses AWS SES)
- ✅ Graceful dependency handling (missing packages don't break the system)
- ✅ Local dev → Production consistency (same code, different configs)

---

### 1. LLM Providers (Language Models)

**Module**: `modules/providers/factory.py`  
**Purpose**: Dynamic LLM provider instantiation for agent conversations

**Available Providers**:
- ✅ **OpenRouter** (default, always available) - 200+ models from multiple providers
- ✅ **OpenAI** (requires `openai>=1.100.0`) - GPT-4, GPT-3.5, etc.
- ✅ **Anthropic** (requires `anthropic>=0.64.0`) - Claude models
- ✅ **Google Gemini** (requires `google-generativeai>=1.31.0`) - Gemini models
- ✅ **Ollama** (requires `langchain-ollama`) - Local models
- ✅ **HuggingFace** (requires `huggingface-hub>=0.33.4`) - Open source models
- ✅ **LiteLLM** (requires `litellm>=1.76.2`) - Unified proxy for 100+ providers

**Configuration**:
- Stored in `Ecosystem.settings['providers']` (JSON field)
- API keys encrypted in database
- Model-specific settings (temperature, max_tokens) per agent
- Dynamic capability detection (no hardcoded model lists)

**Key Features**:
- Streaming support across all providers
- Token counting and cost tracking
- Fallback chains (try OpenRouter → OpenAI → Ollama)
- Provider-specific optimizations (Gemini's native API vs LangChain wrapper)

---

### 2. Storage Providers (File Storage)

**Module**: `modules/storage/factory.py`, `modules/services/file_storage_service.py`  
**API**: `/api/file-storage/providers`  
**UI**: Settings → File Storage Tab

**Available Providers**:
- ✅ **Local Storage** (default, always available) - Filesystem-based
- ✅ **MinIO** (requires `minio>=7.2.0`) - S3-compatible self-hosted
- ✅ **AWS S3** (requires `boto3>=1.34.0`) - Amazon S3
- ✅ **Azure Blob** (requires `azure-storage-blob>=12.19.0`) - Microsoft Azure
- ✅ **Google Cloud Storage** (requires `google-cloud-storage>=2.10.0`) - GCP
- ✅ **Cloudflare R2** (uses boto3, S3-compatible) - Cloudflare edge storage

**Configuration**:
- Per-ecosystem provider settings in `file_storage_providers` table
- Each ecosystem can have multiple providers (one set as default)
- `is_public` flag for CDN/public access
- Versioning support (provider-dependent)

**Key Features**:
- Multipart upload support
- Presigned URLs for direct uploads
- File versioning and lifecycle management
- Content-type detection
- Canonical key generation (ecosystem isolation)
- Cache service integration
- Performance monitoring

**Example Use Cases**:
- **Local Dev**: All ecosystems use local storage
- **Production**: 
  - Ecosystem 1 (Admin) uses MinIO self-hosted
  - Ecosystem 2 (Enterprise) uses AWS S3 with versioning
  - Ecosystem 3 (Startup) uses Cloudflare R2 for cost savings

---

### 3. Email Providers (Notifications & Communications)

**Module**: `modules/email/factory.py`, `modules/services/email_service.py`  
**API**: `/api/email-providers`  
**UI**: Settings → Email Providers Tab  
**Status**: ✅ **Fully Implemented (Phase 1.5)**

**Available Providers**:
- ✅ **SMTP** (default, always available) - Generic SMTP (Gmail, Office365, MailHog)
- ✅ **SendGrid** (requires `sendgrid`) - SendGrid API
- ✅ **AWS SES** (requires `boto3`) - Amazon Simple Email Service
- ✅ **Mailgun** (requires `requests`) - Mailgun API
- ✅ **Postmark** (requires `requests`) - Postmark API

**Configuration**:
- Per-ecosystem provider settings in `email_providers` table
- Encrypted API keys/passwords in `provider_config` JSON field
- Daily sending limits configurable per provider
- Usage tracking with automatic daily reset

**Key Features**:
- HTML and plain text support
- Attachment handling (up to 25MB)
- Inline images (for email templates)
- Priority levels (low, normal, high, urgent)
- Bulk sending support
- Test email functionality (validate config before going live)
- Daily usage tracking with visual progress bars
- Rate limiting (provider-specific)

**Agential Workflows Integration**:
- `send_notification()` tool - Agents can send emails
- `notify_ecosystem_admin()` - Convenience tool for admin alerts
- `send_bulk_notifications()` - Batch email sending
- Used by Summarizer, Admin Agent, Robopsychologist for alerts and reports

**Example Use Cases**:
- **Local Dev**: All ecosystems use SMTP (localhost:1025 MailHog)
- **Production**: 
  - Ecosystem 1 (Admin) uses SMTP to internal mail server
  - Ecosystem 2 (Marketing) uses SendGrid (10k emails/month plan)
  - Ecosystem 3 (Transactional) uses AWS SES (cost-optimized)

---

### 4. Vector Database Providers (Embeddings & Semantic Search)

**Module**: `modules/vector_db/` (multiple implementations)  
**Purpose**: Semantic search, RAG, and long-term memory storage

**Available Providers**:
- ✅ **ChromaDB** (default, requires `chromadb>=0.4.18`) - Local/self-hosted
- ✅ **Qdrant** (requires `qdrant-client>=1.7.0`) - High-performance vector DB
- ✅ **Pinecone** (requires `pinecone-client>=2.2.4`) - Managed cloud vector DB
- ✅ **Weaviate** (requires `weaviate-client>=3.25.3`) - GraphQL vector DB
- ✅ **Milvus** (requires `pymilvus>=2.3.4`) - Open-source vector DB
- ✅ **pgvector** (built-in, PostgreSQL extension) - Database-native vectors

**Configuration**:
- Ecosystem-scoped collections
- Provider-specific connection settings
- Embedding model selection (OpenAI, HuggingFace, local)
- Distance metrics (cosine, euclidean, dot product)

**Key Features**:
- Automatic collection management
- Metadata filtering
- Hybrid search (vector + keyword)
- Namespace isolation (ecosystem/agent-scoped)
- Batch operations
- Collection statistics

---

### 5. Embedding Model Providers

**Purpose**: Convert text to vectors for semantic search and RAG

**Available Providers**:
- ✅ **OpenAI Embeddings** (requires OpenAI API) - ada-002, text-embedding-3
- ✅ **HuggingFace Embeddings** (requires `sentence-transformers`) - Open source models
- ✅ **Voyage AI** (requires `voyageai`) - Specialized embeddings
- ✅ **Cohere** (requires `cohere`) - Multilingual embeddings

**Configuration**:
- Dynamically configured via ecosystem settings
- No hardcoded embedding models
- Dimension-aware (384, 768, 1536, etc.)
- Cost tracking per embedding call

---

### 6. Authentication Providers (OAuth2 & SSO)

**Module**: `modules/api/oauth2.py`  
**API**: `/api/oauth`  
**UI**: Settings → OAuth2 Settings Tab

**Available Providers**:
- ✅ **GitHub OAuth** - Code repository integration
- ✅ **Google OAuth** - Gmail, Drive integration
- ✅ **Microsoft OAuth** - Office 365 integration
- ✅ **Custom OAuth2** - Any OAuth2-compliant provider

**Configuration**:
- Per-ecosystem OAuth2 clients in `oauth2_clients` table
- Client ID/secret encryption
- Redirect URI validation
- Scope management

**Key Features**:
- Token refresh handling
- Credential encryption
- Multi-tenant isolation
- Integration with MCP servers (external tool access)

---

### 7. MCP Servers (Model Context Protocol)

**Module**: `modules/mcp/`, `modules/api/mcp_servers.py`  
**API**: `/api/mcp-servers`  
**UI**: Settings → MCP Servers Tab

**Purpose**: Dynamic tool providers through Model Context Protocol

**Available MCP Servers**:
- ✅ **GitHub MCP** - Repository access, PR creation, code search
- ✅ **PostgreSQL MCP** - Database queries (ecosystem-scoped)
- ✅ **Admin MCP** (internal) - Model sync, capability updates
- ✅ **Firecrawl MCP** - Web scraping and crawling
- ✅ **HeyGen MCP** - Video generation
- 🚧 **Slack MCP** - Messaging integration (planned)
- 🚧 **Notion MCP** - Knowledge base integration (planned)

**Configuration**:
- Per-ecosystem MCP server instances
- OAuth2 credential linkage
- Agent permission management
- Tool discovery and registration

---

### 8. Voice & TTS Providers

**Module**: `modules/voice/` (ElevenLabs primary)  
**Purpose**: Text-to-speech for agent voices

**Available Providers**:
- ✅ **ElevenLabs** (requires API key) - High-quality neural TTS
- 🚧 **OpenAI TTS** (planned) - GPT voice models
- 🚧 **Azure TTS** (planned) - Microsoft cognitive services

**Configuration**:
- API keys in `config/api_keys.yaml`
- Voice ID selection per agent
- Voice settings (stability, similarity_boost)
- WebSocket streaming support

---

### 9. Video Generation Providers

**Module**: `modules/video/`, `modules/api/video.py`  
**API**: `/api/video`

**Available Providers**:
- ✅ **HeyGen** (requires API key) - Avatar-based video generation
- 🚧 **D-ID** (planned) - Talking head videos
- 🚧 **Synthesia** (planned) - Professional video generation

**Configuration**:
- Per-ecosystem video settings
- Cost budgets and limits
- Quality preferences (360p, 720p, 1080p)
- Caching and webhook support

---

## Provider Architecture Benefits

### Multi-Tenant Isolation

**Each ecosystem is completely independent**:
```
Ecosystem 1 (Admin):
├── LLM: OpenRouter
├── Storage: MinIO (self-hosted)
├── Email: SMTP (internal)
├── Vector: ChromaDB (local)
└── Voice: ElevenLabs (shared API key)

Ecosystem 2 (Enterprise Corp):
├── LLM: OpenAI (dedicated account)
├── Storage: AWS S3 (versioned, encrypted)
├── Email: SendGrid (10k/month plan)
├── Vector: Pinecone (production tier)
└── Voice: ElevenLabs (their API key)

Ecosystem 3 (Startup):
├── LLM: OpenRouter (cost-effective)
├── Storage: Cloudflare R2 (cheap egress)
├── Email: AWS SES (pay-per-email)
├── Vector: Qdrant (self-hosted)
└── Voice: None (text-only)
```

**Zero cross-contamination**:
- API keys never shared between ecosystems
- Storage buckets isolated by canonical key prefix
- Vector collections namespaced
- Email sending limits per-ecosystem
- Cost tracking per-ecosystem

### Graceful Degradation

**Missing dependencies don't break the system**:
```python
# Factory pattern with optional providers
EmailProviderFactory.register_optional_provider(
    "sendgrid", 
    SendGridProvider, 
    required_packages=["sendgrid"]
)

# If sendgrid not installed:
# - Provider not available in UI dropdown
# - Existing configs remain intact
# - System continues functioning
# - Error messages guide user to install package
```

### Local Dev → Production Consistency

**Same code, different configs**:
```
Local Development:
✅ All providers use local/free options
✅ MailHog for email (localhost:1025)
✅ MinIO for storage (localhost:9000)
✅ ChromaDB for vectors (local files)
✅ Ollama for LLMs (local models)

Production:
✅ Same codebase
✅ Different ecosystem configs
✅ Cloud providers (SendGrid, S3, Pinecone, OpenAI)
✅ No code changes required
✅ Configuration-driven deployment
```

### Ecosystem-Level Cost Control

**Per-ecosystem budgets and limits**:
- Email providers: Daily sending limits
- LLM providers: Token budgets
- Video generation: Monthly cost caps
- Storage: Quota enforcement
- API rate limiting per ecosystem

### Dynamic Capability Detection

**No hardcoded lists**:
- LLM capabilities detected from provider APIs
- Storage features queried from provider
- Email features based on provider type
- Vector DB capabilities auto-detected

### Testing & Validation

**All providers have test capabilities**:
- Email: Send test email
- Storage: Health check, connectivity test
- LLM: Model availability check
- Vector: Collection creation test
- MCP: Tool discovery test

---

## Adding New Providers

### Pattern for New Provider Types

1. **Create Base Abstract Class** (`modules/[type]/base.py`)
2. **Implement Concrete Providers** (`modules/[type]/provider_name.py`)
3. **Build Factory** (`modules/[type]/factory.py`)
4. **Create Service Layer** (`modules/services/[type]_service.py`)
5. **Define Database Model** (in `modules/models.py`)
6. **Build API Endpoints** (`modules/api/[type]_providers.py`)
7. **Create UI Tab** (`frontend/src/components/settings/[Type]ProvidersTab.tsx`)
8. **Add Seeding** (`modules/seed_complete_database.py`)

### Example: SMS Provider (Future)

Following the same pattern, adding SMS notifications would require:
- `modules/sms/base.py` - BaseSMSProvider
- `modules/sms/twilio.py` - TwilioSMSProvider
- `modules/sms/aws_sns.py` - AWSSNSSMSProvider
- `modules/sms/factory.py` - SMSProviderFactory
- `modules/services/sms_service.py` - Unified service
- DB model: `SMSProvider(ecosystem_id, provider_name, provider_config, is_default, daily_limit)`
- API: `/api/sms-providers` (CRUD + test)
- UI: Settings → SMS Providers tab

**That's it. The pattern is consistent across all provider types.**

---

## Impact on Autonomous AI Ecosystem

The provider architecture enables **true multi-tenant autonomous AI**:

1. **Isolated Ecosystems**: Each tenant controls their infrastructure
2. **Cost Transparency**: Per-ecosystem usage and billing
3. **Security**: Encrypted credentials, zero cross-tenant leakage
4. **Flexibility**: Mix-and-match providers per ecosystem
5. **Scalability**: Add providers without code changes
6. **Extensibility**: New provider types follow same pattern
7. **Local-to-Production**: Consistent developer experience
8. **Graceful Failures**: Missing packages don't break system
9. **Testing**: All providers support validation
10. **Agent Autonomy**: Agents use providers programmatically via tools

**This is what enables LaborForge to be a true multi-tenant autonomous AI platform rather than a single-user chatbot.**

---

## Related Documentation

- **[MCP Infrastructure Overview](../../mcp/MCP_INFRASTRUCTURE_OVERVIEW.md)** - Model Context Protocol integration for external tool providers (Firecrawl, HeyGen, etc.)
- **[MCP Runtime Gateway](../../mcp/MCP_RUNTIME_GATEWAY.md)** - Technical implementation of the Node.js MCP gateway service

## Key Components

### 1. Pydantic Schemas

#### `AgentBase`
**Purpose**: Base schema defining core agent properties.

**Fields**:
- `name`: Agent display name
- `persona`: Agent personality description
- `instructions`: System instructions for agent behavior
- `model`: LLM model identifier
- `provider`: LLM provider name
- `tools`: List of available tools
- `confidence`: Confidence threshold (0.0-1.0)
- `memory_scope`: Memory access scope ("all", "conversation", "none")
- `enabled`: Agent active status
- `is_platform_agent`: System agent flag
- `ecosystem_id`: Associated ecosystem ID

#### `AgentCreate`
**Purpose**: Schema for agent creation requests.

**Inherits**: All fields from `AgentBase`

#### `AgentUpdate`
**Purpose**: Schema for agent update requests.

**Fields**: All fields from `AgentBase` (all optional)

#### `AgentRead`
**Purpose**: Schema for agent response data.

**Inherits**: All fields from `AgentBase` plus:
- `id`: Unique agent identifier
- `slug`: URL-friendly agent identifier
- `created_at`: Creation timestamp
- `updated_at`: Last update timestamp
- `created_by`: Creator user ID

### 2. Database Models

#### `Agent` (AgentModel)
**Purpose**: SQLAlchemy model for agent persistence.

**Key Relationships**:
- `created_by`: Foreign key to User
- `ecosystem_id`: Foreign key to Ecosystem
- `tools`: JSON field for tool configurations

## API Endpoints

### Agent Management Endpoints

#### `GET /agents`
**Purpose**: List all agents accessible to the current user.

**Authentication**: Required (JWT token)

**Parameters**:
- `ecosystem_id`: Current ecosystem context (from dependency)
- `include_archived` (query, optional): If true, includes agents with `lifecycle_status="archived"`. Default false.

**Response**: List of `AgentRead` objects

**Access Control**:
- **Superusers**: Can access agents from any ecosystem
- **Regular Users**: Can only access agents from their assigned ecosystems
- **System Agents**: Automatically included from admin ecosystem (except Admin Agent)

**Example Response**:
```json
[
  {
    "id": 1,
    "name": "Customer Support Agent",
    "slug": "customer-support-agent",
    "persona": "Helpful and professional customer service representative",
    "instructions": "Provide excellent customer support...",
    "model": "gpt-4",
    "provider": "openai",
    "tools": ["web_search", "knowledge_base"],
    "confidence": 0.85,
    "memory_scope": "conversation",
    "enabled": true,
    "is_platform_agent": false,
    "ecosystem_id": 1,
    "created_at": "2025-01-19T10:00:00Z",
    "updated_at": "2025-01-19T10:00:00Z",
    "created_by": 1
  }
]
```

#### `POST /agents`
**Purpose**: Create a new agent.

**Authentication**: Required (JWT token)

**Request Body**: `AgentCreate` object

**Response**: Created `AgentRead` object

**Access Control**:
- **Superusers**: Can create agents in any ecosystem
- **Regular Users**: Can only create agents in their assigned ecosystems

**Example Request**:
```json
{
  "name": "Marketing Assistant",
  "persona": "Creative marketing professional",
  "instructions": "Help with marketing campaigns and content creation",
  "model": "gpt-4",
  "provider": "openai",
  "tools": ["web_search", "image_generator"],
  "confidence": 0.9,
  "memory_scope": "all",
  "enabled": true,
  "is_platform_agent": false
}
```

#### `GET /agents/{agent_id}`
**Purpose**: Get specific agent by ID.

**Authentication**: Required (JWT token)

**Parameters**:
- `agent_id`: Agent identifier

**Response**: `AgentRead` object

**Access Control**:
- **Superusers**: Can access any agent
- **Regular Users**: Can only access agents in their assigned ecosystems

**Error Responses**:
- `404 Not Found`: Agent not found or not accessible

#### `PUT /agents/{agent_id}`
**Purpose**: Update an existing agent.

**Authentication**: Required (JWT token)

**Parameters**:
- `agent_id`: Agent identifier

**Request Body**: `AgentUpdate` object

**Response**: Updated `AgentRead` object

**Access Control**:
- **Superusers**: Can update any agent
- **Regular Users**: Can only update agents in their assigned ecosystems

**Example Request**:
```json
{
  "name": "Updated Marketing Assistant",
  "confidence": 0.95,
  "tools": ["web_search", "image_generator", "social_media"]
}
```

---

## Agent Lifecycle and Forking (Timeboxing)

LaborForge supports agent lifecycle transitions:
- `active` -> `archiving` (restricted tool surface) -> `archived` (cannot execute)

Lifecycle fields are returned on `AgentRead`:
- `lifecycle_enabled`, `lifespan_days`, `expires_at`, `archived_at`, `lifecycle_status`, `lifecycle_restrictions`, `days_until_expiration`

### Lifecycle Endpoints

All lifecycle endpoints require ecosystem `admin|owner` role (or superuser).

#### `POST /agents/{agent_id}/lifecycle/flag-archiving`
- **Purpose**: Enter `archiving` mode and set `expires_at`.
- **Body**:
  - `days_until_expiration` (int, 1..365)
  - `restrictions` (object, optional): allowlists applied during archiving

#### `POST /agents/{agent_id}/lifecycle/extend`
- **Purpose**: Extend `expires_at` while in `archiving`.
- **Body**:
  - `additional_days` (int, 1..365)

#### `POST /agents/{agent_id}/lifecycle/cancel-archiving`
- **Purpose**: Return to `active` and clear the expiration.

#### `POST /agents/{agent_id}/lifecycle/archive`
- **Purpose**: Immediately archive an agent (`lifecycle_status="archived"`, `enabled=false`).

### Forking Endpoint (Successor Workflow)

Forking is used for “reactivation”: archived agents remain as source artifacts, but a new successor agent can be forked from them.

#### `POST /agents/{agent_id}/fork`
- **Purpose**: Clone an agent into a new agent instance with lineage.
- **Behavior**:
  - Creates a new `Agent` with `forked_from_id` set
  - Inserts an `AgentFork` row for attribution/audit
  - Increments `fork_count` on the source agent
  - Successor starts as `lifecycle_status="active"`

#### `DELETE /agents/{agent_id}`
**Purpose**: Delete an agent.

**Authentication**: Required (JWT token)

**Parameters**:
- `agent_id`: Agent identifier

**Response**: Success confirmation

**Access Control**:
- **Superusers**: Can delete any agent
- **Regular Users**: Can only delete agents in their assigned ecosystems

**Error Responses**:
- `404 Not Found`: Agent not found
- `403 Forbidden`: Insufficient permissions

### Agent Tool Configuration Endpoints

#### `GET /agents/{agent_id}/tools-with-prompts`
**Purpose**: Get agent's configured tools with prompts.

**Authentication**: Required (JWT token)

**Parameters**:
- `agent_id`: Agent identifier

**Response**: List of tool configurations with prompts

**Access Control**:
- **Superusers**: Can access any agent's tools
- **Regular Users**: Can only access tools for agents in their assigned ecosystems

#### `POST /agents/{agent_id}/tools/{tool_id}/configure`
**Purpose**: Configure a specific tool for an agent.

**Authentication**: Required (JWT token)

**Parameters**:
- `agent_id`: Agent identifier
- `tool_id`: Tool identifier

**Request Body**: Tool configuration data

**Response**: Updated tool configuration

**Access Control**:
- **Superusers**: Can configure tools for any agent
- **Regular Users**: Can only configure tools for agents in their assigned ecosystems

## Business Logic

### 1. Agent Creation Process

```python
def create_agent(payload: AgentCreate, user: User, ecosystem_id: int):
    # 1. Validate ecosystem membership (unless superuser)
    if not user.is_superuser:
        require_ecosystem_membership(user, ecosystem_id)
    
    # 2. Prepare agent data
    data = payload.model_dump()
    data.pop("ecosystem_id", None)  # Remove duplicate ecosystem_id
    
    # 3. Generate unique slug if not provided
    provided_slug = data.get("slug")
    if not provided_slug or not isinstance(provided_slug, str):
        data["slug"] = _generate_unique_slug(db, data.get("name") or "agent")
    
    # 4. Create agent record
    agent = AgentModel(**data, ecosystem_id=ecosystem_id)
    
    # 5. Save to database
    db.add(agent)
    db.commit()
    db.refresh(agent)
    
    return agent
```

### 2. Ecosystem Access Control

```python
def get_accessible_agents(user: User, ecosystem_id: int):
    # Get agents from current ecosystem
    ecosystem_agents = db.query(AgentModel).filter_by(ecosystem_id=ecosystem_id).all()
    
    # Get system agents from admin ecosystem (if not already in admin ecosystem)
    admin_ecosystem = db.query(Ecosystem).filter_by(slug="admin").first()
    system_agents = []
    
    if admin_ecosystem and ecosystem_id != admin_ecosystem.id:
        # Get system agents but EXCLUDE the Admin Agent
        system_agents = db.query(AgentModel).filter(
            AgentModel.ecosystem_id == admin_ecosystem.id,
            AgentModel.is_platform_agent == True,
            AgentModel.name != "Admin Agent"  # Exclude Admin Agent from distribution
        ).all()
    
    # Combine ecosystem agents with system agents
    all_agents = ecosystem_agents + system_agents
    return all_agents
```

### 3. Slug Generation

```python
def _generate_unique_slug(db: Session, name: str, ecosystem_id: int):
    base_slug = slugify(name)
    slug = base_slug
    counter = 1
    
    while db.query(AgentModel).filter(
        AgentModel.slug == slug,
        AgentModel.ecosystem_id == ecosystem_id
    ).first():
        slug = f"{base_slug}-{counter}"
        counter += 1
    
    return slug
```

### 4. System Agent Distribution

**Purpose**: System agents from the admin ecosystem are automatically distributed to other ecosystems.

**Key Features**:
- System agents are available across all ecosystems
- Admin Agent is excluded from distribution (admin-only)
- System agents maintain their original ecosystem association
- Regular users can access system agents in addition to ecosystem-specific agents

## Data Validation

### 1. Agent Name Validation
- **Required**: Agent name must be provided
- **Length**: 1-100 characters
- **Uniqueness**: Must be unique within ecosystem
- **Characters**: Alphanumeric, spaces, hyphens, underscores

### 2. Model and Provider Validation
- **Model**: Must be valid for specified provider
- **Provider**: Must be configured and available
- **Compatibility**: Model-provider combination must be valid

### 3. Tool Configuration Validation
- **Format**: Must be valid JSON array
- **Tools**: Each tool must be available in tool registry
- **Parameters**: Tool parameters must be valid

### 4. Confidence Validation
- **Range**: Must be between 0.0 and 1.0
- **Type**: Must be numeric
- **Default**: 0.85 if not specified

## Error Handling

### Common Error Responses

#### 400 Bad Request
```json
{
  "detail": "Invalid agent configuration",
  "errors": {
    "name": "Agent name is required",
    "model": "Invalid model for provider"
  }
}
```

#### 401 Unauthorized
```json
{
  "detail": "Authentication required"
}
```

#### 403 Forbidden
```json
{
  "detail": "Insufficient permissions for this ecosystem"
}
```

#### 404 Not Found
```json
{
  "detail": "Agent not found"
}
```

#### 409 Conflict
```json
{
  "detail": "Agent name already exists in this ecosystem"
}
```

#### 422 Validation Error
```json
{
  "detail": "Validation error",
  "errors": [
    {
      "field": "confidence",
      "message": "Must be between 0.0 and 1.0"
    }
  ]
}
```

## Usage Examples

### 1. Create a New Agent
```python
import requests

agent_data = {
    "name": "Research Assistant",
    "persona": "Analytical research specialist",
    "instructions": "Help with research tasks and data analysis",
    "model": "gpt-4",
    "provider": "openai",
    "tools": ["web_search", "data_analysis"],
    "confidence": 0.9,
    "memory_scope": "all",
    "enabled": True
}

response = requests.post(
    "/agents",
    headers={"Authorization": f"Bearer {token}"},
    json=agent_data
)

if response.status_code == 200:
    agent = response.json()
    print(f"Created agent: {agent['name']} (ID: {agent['id']})")
```

### 2. List User's Agents
```python
response = requests.get(
    "/agents",
    headers={"Authorization": f"Bearer {token}"}
)

if response.status_code == 200:
    agents = response.json()
    for agent in agents:
        print(f"- {agent['name']} ({agent['slug']})")
```

### 3. Update Agent Configuration
```python
update_data = {
    "confidence": 0.95,
    "tools": ["web_search", "data_analysis", "report_generator"]
}

response = requests.put(
    f"/agents/{agent_id}",
    headers={"Authorization": f"Bearer {token}"},
    json=update_data
)

if response.status_code == 200:
    updated_agent = response.json()
    print(f"Updated agent: {updated_agent['name']}")
```

### 4. Configure Agent Tools
```python
tool_config = {
    "prompt": "Search for relevant information about the topic",
    "parameters": {
        "max_results": 10,
        "timeout": 30
    }
}

response = requests.post(
    f"/agents/{agent_id}/tools/{tool_id}/configure",
    headers={"Authorization": f"Bearer {token}"},
    json=tool_config
)

if response.status_code == 200:
    print("Tool configured successfully")
```

### 5. Get Agent Tools with Prompts
```python
response = requests.get(
    f"/agents/{agent_id}/tools-with-prompts",
    headers={"Authorization": f"Bearer {token}"}
)

if response.status_code == 200:
    tools = response.json()
    for tool in tools:
        print(f"Tool: {tool['name']}")
        print(f"Prompt: {tool['prompt']}")
```

## Dependencies

### External Libraries
- `fastapi`: Web framework
- `pydantic`: Data validation
- `sqlalchemy`: Database ORM
- `slugify`: URL-friendly string generation

### Internal Modules
- `modules.database`: Database connection
- `modules.models`: Database models
- `modules.api.auth`: Authentication
- `modules.api.utils`: Utility functions
- `modules.logging_utils`: Performance logging

## Performance Considerations

### 1. Database Queries
- Use efficient queries with proper indexing
- Implement pagination for large agent lists
- Cache frequently accessed agent configurations

### 2. Validation
- Validate agent configurations before database operations
- Use database constraints for data integrity
- Implement efficient slug uniqueness checks

### 3. Logging
- Log agent creation and modification events
- Track performance metrics for monitoring
- Implement audit trails for compliance

## Security Considerations

### 1. Access Control
- Enforce ecosystem-based access control
- Validate user permissions for agent operations
- Prevent unauthorized agent modifications

### 2. Data Validation
- Sanitize input data to prevent injection attacks
- Validate tool configurations for security
- Implement rate limiting for agent operations

### 3. Audit Logging
- Log all agent modifications
- Track user actions for compliance
- Monitor for suspicious agent configurations

## Agent Execution Flow (Runtime Architecture)

This section bridges the gap between the CRUD API (this module) and the actual execution of agents in conversations.

### From API Schema to Running Agent

When a user sends a chat message, the agent goes through this complete lifecycle:

```
┌─────────────────────────────────────────────────────────────────┐
│                    1. HTTP Chat Request                         │
│  POST /api/conversations/{id}/messages                          │
│  Body: {content: "user message", agent_id: 123}                 │
└────────────────────────────┬────────────────────────────────────┘
                             │
                             ▼
┌─────────────────────────────────────────────────────────────────┐
│                    2. Agent Lookup (This Module)                │
│  modules/api/agents.py:list_agents() or get_agent()             │
│  → Retrieves AgentRead schema from database                     │
│  → Validates ecosystem membership & permissions                 │
│  → Returns: {id, name, model, provider, tools, instructions}    │
└────────────────────────────┬────────────────────────────────────┘
                             │
                             ▼
┌─────────────────────────────────────────────────────────────────┐
│                    3. Provider Factory                          │
│  modules/providers/factory.py:get_llm_client()                  │
│  → Resolves API keys from ecosystem config                      │
│  → Creates BaseLLMClient (OpenAI/Anthropic/Gemini/etc.)        │
│  → Configures model capabilities, rate limits, fallbacks        │
│  → Returns: LangChain-compatible LLM instance                   │
└────────────────────────────┬────────────────────────────────────┘
                             │
                             ▼
┌─────────────────────────────────────────────────────────────────┐
│                    4. Tool Registry                             │
│  config/tools/example_tool_registry.yaml                        │
│  → Loads tool definitions for agent.tools list                  │
│  → Validates tool availability in ecosystem                     │
│  → Creates LangGraph ToolNode instances                         │
│  → Tools: web_search, memory_save, browser, MCP tools          │
└────────────────────────────┬────────────────────────────────────┘
                             │
                             ▼
┌─────────────────────────────────────────────────────────────────┐
│                    5. LangGraph Construction                    │
│  modules/conversations/graph_factory.py:build_graph()           │
│  → GraphFactory._build_single_agent_graph_with_memory()        │
│  → Injects system prompt from agent.instructions               │
│  → Binds tools to LLM                                           │
│  → Configures memory based on agent.memory_scope:              │
│      "all" → Vector database + full history                     │
│      "conversation" → LangGraph checkpointing only              │
│      "none" → Stateless execution                               │
│  → Compiles StateGraph with PostgreSQL checkpointer            │
└────────────────────────────┬────────────────────────────────────┘
                             │
                             ▼
┌─────────────────────────────────────────────────────────────────┐
│                    6. Graph Execution                           │
│  modules/conversations/graph_executor.py:execute()              │
│  → ConversationGraphExecutor.execute()                          │
│  → LangGraph state machine runs:                                │
│      agent_node → (decision) → tool_node → agent_node          │
│  → Tool calls handled by LangGraph ToolNode                     │
│  → Streams responses via Server-Sent Events (SSE)              │
│  → State persisted to PostgreSQL checkpointer                   │
└────────────────────────────┬────────────────────────────────────┘
                             │
                             ▼
┌─────────────────────────────────────────────────────────────────┐
│                    7. Response & Analytics                      │
│  → Final response saved to messages table                       │
│  → Token usage tracked (cost_tracker.py)                        │
│  → Analytics collected (analytics_collector.py)                 │
│  → Streamed to frontend via SSE                                 │
└─────────────────────────────────────────────────────────────────┘
```

### Key Implementation Details

#### 1. Agent Schema to LLM Client
```python
# modules/providers/factory.py
llm_client = get_llm_client(
    provider=agent.provider,  # "openai", "anthropic", etc.
    cfg=ecosystem_config,      # From database settings
    ecosystem_id=agent.ecosystem_id,
    agent_id=agent.id,
    use_litellm=True           # Prefer LiteLLM when applicable
)

# Returns BaseLLMClient with methods:
llm = llm_client.to_langchain_model(temperature=0.7)
```

**Location**: [`modules/providers/factory.py:66-76`](mdc:modules/providers/factory.py)

#### 2. Tool Loading and Binding
```python
# modules/conversations/graph_factory.py
base_tools = self._get_agent_tools(agent)  # From agent.tools list
memory_tools = list(MEMORY_TOOLS)          # save/recall/update/delete
all_tools = base_tools + memory_tools

# LangGraph binds tools to LLM
llm_with_tools = llm.bind_tools(all_tools)
```

**Location**: [`modules/conversations/graph_factory.py:181-182`](mdc:modules/conversations/graph_factory.py)

#### 3. Memory Injection
```python
# Different strategies based on agent.memory_scope

if memory_scope == "all":
    # Vector database + full context
    memory_store = get_memory_store(db, ecosystem_id)
    relevant_memories = memory_store.search(query, limit=10)
    # Injected into system prompt via PromptBudgetManager
    
elif memory_scope == "conversation":
    # LangGraph checkpointing only
    checkpointer = PostgresSaver(connection)
    graph = compiled_graph.compile(checkpointer=checkpointer)
    
elif memory_scope == "none":
    # No persistence, fresh context each time
    graph = compiled_graph.compile()
```

**Location**: [`modules/conversations/graph_factory.py:114-195`](mdc:modules/conversations/graph_factory.py)

#### 4. State Management
```python
# LangGraph state schema
state = {
    "messages": [HumanMessage, AIMessage, ToolMessage],
    "input": "current user message",
    "agent_config": {agent metadata},
    "iteration_count": 0,
    "max_iterations": 2,
    "needs_tools": False,
    "tool_result": None
}
```

**Location**: [`docs/features/LANGGRAPH_IMPLEMENTATION.md:38-52`](mdc:docs/features/LANGGRAPH_IMPLEMENTATION.md)

#### 5. Streaming Response
```python
# modules/conversations/graph_executor.py
async for chunk in graph.astream_events(state, version="v1"):
    if chunk["event"] == "on_chat_model_stream":
        yield chunk["data"]["content"]
    elif chunk["event"] == "on_tool_start":
        yield f"[Tool: {chunk['name']}]"
```

**Location**: [`modules/api/conversations.py:749-754`](mdc:modules/api/conversations.py) (`_generate_agent_response`)

### What Happens in Each Node

#### Agent Node
1. Receives current state with message history
2. LLM generates response OR decides to call tools
3. If tool call: Adds ToolMessage to state, routes to tool_node
4. If final response: Routes to END

#### Tool Node
1. Receives tool call request from agent
2. Executes tool via LangGraph ToolNode (native integration)
3. Returns result as ToolMessage
4. Routes back to agent_node for interpretation

#### Memory Integration
- **Before agent_node**: Relevant memories injected into system prompt
- **During execution**: Memory tools available (save_memory, recall_memory, etc.)
- **After execution**: State checkpointed to PostgreSQL (if enabled)

### Entry Points for Execution

| Component | File | Purpose |
|-----------|------|---------|
| **Chat API** | `modules/api/conversations.py` | HTTP endpoint for messages |
| **Graph Factory** | `modules/conversations/graph_factory.py` | Builds LangGraph instances |
| **Graph Executor** | `modules/conversations/graph_executor.py` | Executes graphs with streaming |
| **Unified Agent** | `modules/agents/unified_agent.py` | Alternative agent implementation |

### Troubleshooting Execution Issues

| Symptom | Likely Cause | Check |
|---------|--------------|-------|
| Agent not responding | Provider API key missing | `config/api_keys.yaml` for ecosystem |
| Tools not working | Tool not in registry | `config/tools/` definitions |
| Memory not persisting | memory_scope="none" | Check agent.memory_scope setting |
| Streaming cuts off | Rate limit hit | Provider quota in ecosystem config |
| Wrong model used | Hardcoded fallback | Ensure dynamic model selection |

### Implementation Status

✅ **Complete**:
- LangGraph state machine execution
- Provider factory dynamic instantiation
- Tool binding and execution via ToolNode
- Memory injection (vector + checkpointing)
- Streaming responses via SSE
- PostgreSQL checkpointer for state

🚧 **Partially Implemented**:
- Tool registry (some tools still hardcoded in code vs YAML)
- MCP tool integration (external services like Firecrawl work, but not all documented)
- Prompt budget management (exists but not fully optimized)

❌ **Not Yet Implemented**:
- Agent collaboration (multi-agent graphs planned)
- Agent-to-agent conversations (backend exists, UI incomplete)
- Real-time agent performance monitoring dashboard

### Related Documentation

- **LangGraph Implementation**: [`docs/features/LANGGRAPH_IMPLEMENTATION.md`](mdc:docs/features/LANGGRAPH_IMPLEMENTATION.md) - Detailed graph architecture
- **Provider Factory**: [`modules/providers/factory.py`](mdc:modules/providers/factory.py) - LLM client creation patterns
- **Conversation API**: [`modules/api/conversations.py`](mdc:modules/api/conversations.py) - Chat endpoints
- **Tool Registry**: [`config/tools/example_tool_registry.yaml`](mdc:config/tools/example_tool_registry.yaml) - Tool definitions

---

## Testing

### Unit Tests
- Test agent CRUD operations
- Test validation logic
- Test slug generation
- Test ecosystem access control

### Integration Tests
- Test complete agent lifecycle
- Test multi-tenant access control
- Test tool configuration validation
- Test system agent distribution

### Security Tests
- Test access control enforcement
- Test input validation
- Test authorization bypass attempts
- Test data sanitization

## Maintenance

### Regular Tasks
- Monitor agent performance metrics
- Review and update agent configurations
- Clean up unused or disabled agents
- Update tool configurations as needed

### Monitoring
- Track agent creation and usage patterns
- Monitor performance metrics
- Alert on configuration errors
- Monitor access patterns for security

## Future Enhancements

### Planned Features
- Agent versioning and rollback
- Advanced agent analytics
- Agent marketplace and sharing
- Automated agent optimization
- Agent collaboration features

### Performance Improvements
- Agent configuration caching
- Bulk agent operations
- Advanced query optimization
- Real-time performance monitoring