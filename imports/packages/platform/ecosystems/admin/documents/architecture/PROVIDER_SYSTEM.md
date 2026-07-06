# Provider System

## Multi-Provider Architecture for LLM, Storage, and Services

**Version**: 1.0.0
**Audience:** Operators + Admin Agent  
**Status:** Shipped reference  
**Last Updated:** June 2026


---

## Overview

The platform abstracts external services through provider interfaces. This enables multi-tenant credential isolation, automatic failover, and consistent behavior across different backends. All provider access goes through factories that handle credential resolution, health checking, and client creation.

**Key Principle**: Never instantiate provider clients directly. Always use the factory functions.

---

## Provider Types

| Type | Purpose | Implementations |
|------|---------|-----------------|
| **LLM** | Text generation, chat, embeddings | OpenAI, Anthropic, Google, OpenRouter, Ollama, DeepSeek, Groq |
| **Storage** | File and blob storage | Local, S3, Azure Blob, GCS, MinIO, Cloudflare R2 |
| **Vector** | Vector embeddings and search | ChromaDB, PGVector, Qdrant, Milvus, Pinecone |
| **Secrets** | Secret management | Database, GCP Secret Manager, AWS Secrets Manager, Azure Key Vault, HashiCorp Vault |
| **Email** | Transactional email | SendGrid, Postmark, Mailgun, SMTP |
| **Voice** | TTS and STT | ElevenLabs, Deepgram, OpenAI Realtime |
| **Phone** | Voice calls | Twilio |
| **Search** | Web search | Tavily, SearXNG, Jina |
| **Database** | Per-ecosystem databases | PostgreSQL |

---

## LLM Client Factory

### Primary Entry Point

```python
from modules.providers.factory import get_llm_client

client = get_llm_client(
    provider="openai",
    cfg=ecosystem_config,
    ecosystem_id=3,
    agent_id=42,
    use_litellm=True,
    check_health=True,
    model="gpt-4o"
)
```

### Parameters

| Parameter | Purpose |
|-----------|---------|
| `provider` | Provider slug (openai, anthropic, etc.) |
| `cfg` | Configuration dict (from cascading config) |
| `ecosystem_id` | For credential resolution |
| `agent_id` | For context/logging |
| `use_litellm` | Use LiteLLM wrapper (default: True) |
| `check_health` | Fail fast if provider unhealthy |
| `model` | Model name for health check |

### What the Factory Does

1. **Health Check** (if enabled): Query circuit breaker state, raise `LLMTransientError` if provider is unhealthy
2. **LiteLLM Decision**: Route to LiteLLM wrapper or native client based on provider
3. **Credential Lookup**: Use `UnifiedCredentialService` with cascading
4. **Client Creation**: Instantiate appropriate client class with credentials

---

## Credential Resolution

### UnifiedCredentialService

Single entry point for all credential operations:

```python
from modules.services.credential_service import UnifiedCredentialService

credential_service = UnifiedCredentialService(db, ecosystem_id=3)
creds = credential_service.get_provider_credentials("openai")

if creds.is_expired:
    raise CredentialExpiredError(...)

api_key = creds.api_key
endpoint = creds.custom_endpoint
config = creds.custom_config
```

### Credential Naming Convention

| Pattern | Example | Purpose |
|---------|---------|---------|
| `api:{provider}:api_key` | `api:openai:api_key` | Primary API key |
| `api:{provider}:endpoint` | `api:openai:endpoint` | Custom endpoint URL |
| `api:{provider}:config` | `api:openai:config` | JSON config blob |
| `mcp:{server_id}:{cred}` | `mcp:tavily:api_key` | MCP server credentials |
| `oauth:{provider}:{type}` | `oauth:google:access_token` | OAuth tokens |
| `tool:{tool}:{cred}` | `tool:jina:api_key` | Tool-specific credentials |

### Cascading Policy

```
Ecosystem-specific credentials
         ↓ (if not found)
Admin ecosystem credentials (ecosystem_id=1)
         ↓ (if not found)
CredentialNotFoundError
```

**Important**: Only system ecosystems (`is_system=True`) can fall back to admin credentials. Tenant ecosystems are isolated.

### ProviderCredentials Object

```python
@dataclass
class ProviderCredentials:
    provider: str
    api_key: Optional[str]
    custom_endpoint: Optional[str]
    custom_config: Dict[str, Any]
    is_configured: bool
    source_ecosystem_id: Optional[int]  # Where credential came from
    expires_at: Optional[datetime]
    is_expired: bool
```

---

## LiteLLM Integration

Most LLM calls go through LiteLLM for unified interface:

### Benefits

- Consistent API across 100+ providers
- Automatic retry with backoff
- Response caching
- Token counting
- Cost tracking

### Model Name Format

LiteLLM expects provider-prefixed model names:

| Provider | Format | Example |
|----------|--------|---------|
| OpenAI | `openai/{model}` | `openai/gpt-4o` |
| Anthropic | `anthropic/{model}` | `anthropic/claude-3-5-sonnet-20241022` |
| OpenRouter | `openrouter/{org}/{model}` | `openrouter/google/gemini-2.5-flash-lite` |
| Ollama | `ollama/{model}` | `ollama/llama3.2` |

### Configuration

```python
# modules/providers/litellm_config_manager.py
litellm.api_key = api_key
litellm.api_base = custom_endpoint  # If provided
litellm.drop_params = True  # Ignore unsupported params
```

---

## Provider Health & Circuit Breaker

### Circuit States

| State | Behavior |
|-------|----------|
| `closed` | Normal operation, requests flow through |
| `open` | All requests fail immediately (no API calls) |
| `half_open` | Limited test requests to check recovery |

### Triggering Open State

- **Auth failures** (401/403): Immediate open, requires manual fix
- **Rate limiting** (429): Open with retry-after timer
- **Server errors** (500+): Open after consecutive failures

### Recording Calls

```python
from modules.services.provider_health_service import ProviderHealthService

service = ProviderHealthService()

# Record successful call
await service.record_call_async(
    provider="openai",
    model="gpt-4o",
    ecosystem_id=1,
    success=True,
    latency_ms=245,
    prompt_tokens=100,
    completion_tokens=50,
    cost_cents=5
)

# Check health before use
if service.is_healthy("openai"):
    # Safe to use
else:
    # Use fallback or queue for later
```

### Sitewide Notices

When a circuit trips, the system creates a `SitewideNotice` to inform users:

- Rate limited: "LLM Provider Rate Limited: openai"
- Auth failure: "LLM Provider Authentication Failed: openai"
- Server error: "LLM Provider Unavailable: openai"

---

## Rate Limiting

### Per-Provider Limits

```python
@dataclass
class ProviderRateLimitConfig:
    requests_per_minute: int = 60
    tokens_per_minute: int = 100000
    concurrent_requests: int = 10
```

### Ecosystem Slot Release

When an ecosystem is disabled by degradation, its rate limit slots are released:

```python
rate_limiter.release_ecosystem_slots(ecosystem_id)
```

This allows other ecosystems to use the freed capacity.

---

## Model Resolution

### UnifiedModelResolver

Resolves model strings to actual model IDs:

```python
from modules.providers.unified_model_resolver import UnifiedModelResolver

resolver = UnifiedModelResolver(db)
resolved = resolver.resolve_model(
    provider="openrouter",
    model="google/gemini-2.5-flash-lite",
    ecosystem_id=1
)
```

### Model Validation

During seeding, agent model configurations are validated:

1. Check provider exists and is enabled
2. Check model format matches provider conventions
3. Check API key exists (for cloud providers)
4. If invalid → agent disabled + `DegradationState` created

---

## Storage Providers

### Factory Pattern

```python
from modules.storage.factory import get_storage_service

storage = get_storage_service(ecosystem_id=3)
result = await storage.upload_file(file_data, filename, content_type)
```

### Supported Providers

| Provider | Config Key | Use Case |
|----------|------------|----------|
| `local` | `DEFAULT_STORAGE_PROVIDER=local` | Development |
| `aws_s3` | `DEFAULT_STORAGE_PROVIDER=aws_s3` | AWS deployments |
| `google_cloud_storage` | `DEFAULT_STORAGE_PROVIDER=google_cloud_storage` | GCP deployments |
| `azure_blob` | `DEFAULT_STORAGE_PROVIDER=azure_blob` | Azure deployments |
| `minio` | `DEFAULT_STORAGE_PROVIDER=minio` | Self-hosted S3-compatible |
| `cloudflare_r2` | `DEFAULT_STORAGE_PROVIDER=cloudflare_r2` | Edge storage |

---

## Vector Providers

### Factory Pattern

```python
from modules.providers.vector_factory import get_vector_provider

vector = get_vector_provider(
    provider_type="chroma",
    ecosystem_id=3
)
```

### Supported Providers

| Provider | Use Case |
|----------|----------|
| `chroma` | Default, local development |
| `pgvector` | PostgreSQL-native embeddings |
| `qdrant` | High-performance vector search |
| `milvus` | Large-scale deployments |
| `pinecone` | Managed cloud service |

---

## Secrets Providers

### Factory Pattern

```python
from modules.providers.secrets.factory import get_secrets_provider

secrets = get_secrets_provider()
value = secrets.get_secret("api:openai:api_key")
```

### Environment-Based Selection

Set `SECRETS_PROVIDER` environment variable:

| Value | Provider |
|-------|----------|
| `database` | Default, secrets in DB (encrypted) |
| `gcp` | GCP Secret Manager |
| `aws` | AWS Secrets Manager |
| `azure` | Azure Key Vault |
| `hashicorp` | HashiCorp Vault |

### GCP Secret Manager Benefits

- Persists secrets across database resets
- Survives VM replacement
- Centralized management in GCP console

---

## Capability Detection

### Provider Capabilities

```python
from modules.providers.capabilities import ProviderCapabilities

caps = detect_provider_capabilities("openai", "gpt-4o")
# Returns: ProviderCapabilities(
#     provider="openai",
#     model="gpt-4o",
#     supports_streaming=True,
#     supports_function_calling=True,
#     supports_vision=True,
#     max_tokens=128000,
#     ...
# )
```

### Used For

- Tool injection (only inject if function calling supported)
- Vision analysis (only enable if vision supported)
- Token budgeting (respect max_tokens)
- Streaming (enable if supported)

---

## Key Files

| File | Purpose |
|------|---------|
| `modules/providers/factory.py` | LLM client factory |
| `modules/services/credential_service.py` | Credential resolution |
| `modules/providers/litellm_unified.py` | LiteLLM wrapper |
| `modules/services/provider_health_service.py` | Circuit breaker |
| `modules/providers/llm_rate_limiter.py` | Rate limiting |
| `modules/providers/model_resolver.py` | Model name resolution |
| `modules/storage/factory.py` | Storage provider factory |
| `modules/providers/vector_factory.py` | Vector provider factory |
| `modules/providers/secrets/factory.py` | Secrets provider factory |

---

## Troubleshooting

### "Provider X is not supported"

Check `modules/providers/registry.py` for registered providers.

### "Credentials for provider expired"

Rotate credentials in the admin UI or via API.

### Circuit Breaker Stuck Open

```python
# Force reset (use carefully)
from modules.services.provider_health_service import ProviderHealthService
service = ProviderHealthService()
service.reset_circuit("openai")
```

### Cascading Not Working

Check if ecosystem has `is_system=True` in database. Only system ecosystems get admin fallback.

---

## Best Practices

1. **Always use factories** - Never instantiate clients directly
2. **Check health first** - Use `check_health=True` for critical paths
3. **Handle CredentialExpiredError** - Provide clear user feedback
4. **Monitor circuit states** - Dashboard shows provider health
5. **Use LiteLLM** - Benefits outweigh minor overhead
