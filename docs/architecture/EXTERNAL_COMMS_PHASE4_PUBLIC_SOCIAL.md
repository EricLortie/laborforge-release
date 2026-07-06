# Phase 4 — Public Social Fan-Out

**Status**: DRAFT — no code yet
**Effort**: ~14-18 days
**Depends on**: Phase 0 (plumbing — especially fan-out routing). Phase 2 ActivityPub agent tooling is helpful for testing the fan-out pattern.
**Owner**: TBD
**Parent**: [`EXTERNAL_COMMS_ROADMAP.md`](EXTERNAL_COMMS_ROADMAP.md)

## TL;DR

Five public social platforms — Bluesky, Mastodon (direct API), X (Twitter), LinkedIn, Threads — all behind one generalized `post_status_update(...)` MCP tool. Fan-out routing is the dominant pattern: a tenant configures Mastodon + Bluesky + X + Threads and a single agent post hits all four.

This is Phase 4 because each platform's API has its own quirks (rate limits, partner approvals, content moderation hooks) worth getting right one at a time. **Phase 4 is sequential, not parallel.**

## Goals

- Build `BaseSocialProvider` and ship 5 concrete providers.
- Single `post_status_update(text, ...)` MCP tool with optional per-provider override.
- Fan-out routing pattern as the default for `social_post` channel.
- Per-provider character-limit + content-warning + media-upload handling.
- Inbound webhook for replies / mentions / follows where supported.
- Compliance per platform (X has commercial-tier rules; LinkedIn requires partner approval; Mastodon honors instance-specific moderation).

## Non-goals

- **No federated identity-per-agent.** Each ecosystem has one account per platform. Per-agent identities are a much bigger project.
- **No Instagram, Facebook, YouTube posting.** Meta and Google's video/photo platforms have heavyweight partner-approval flows; defer to Phase 5+ if demand.
- **No analytics dashboards.** Posting works; surfacing engagement metrics is a separate analytics-feature project.
- **No content scheduling.** Agents post immediately; scheduling is a workflow concern, not a provider concern.

## Definition of Done — overall

| # | Item | How to verify |
|---|---|---|
| 1 | `BaseSocialProvider` abstraction | All 5 providers conform |
| 2 | `post_status_update(text, ...)` MCP tool with fan-out routing | Single call posts to N configured providers |
| 3 | Per-provider character-limit handling (truncation OR thread-splitting) | Long text test posted to all providers correctly |
| 4 | Media upload supported per provider's capabilities | Image + video tested where applicable |
| 5 | Inbound: replies + mentions reach the agent (where webhooks supported) | Test reply triggers agent response |
| 6 | Per-tenant rate limits + cost guard | Forced burst trips guard |
| 7 | Compliance: each provider's content-moderation rules respected | Forced disallowed content → declined |
| 8 | Smoke test per provider | Real round-trip to test account |

## Deliverables — `BaseSocialProvider`

```python
# modules/social_providers/base.py
class BaseSocialProvider(ABC):
    name: str         # 'bluesky' | 'mastodon' | 'x_twitter' | 'linkedin' | 'threads'

    char_limit: int   # provider-specific
    supports_media: bool
    supports_polls: bool
    supports_content_warnings: bool

    @abstractmethod
    async def post_status(
        self,
        *,
        text: str,
        visibility: str = "public",
        in_reply_to: Optional[str] = None,
        media: Optional[List[MediaUpload]] = None,
        content_warning: Optional[str] = None,
        idempotency_key: str,
    ) -> PostResult: ...

    @abstractmethod
    async def reply_to_status(self, status_id: str, text: str, **kwargs) -> PostResult: ...

    @abstractmethod
    async def boost_or_repost(self, status_id: str) -> Optional[PostResult]: ...

    @abstractmethod
    async def follow(self, actor_id: str) -> bool: ...

    @abstractmethod
    async def health_check(self) -> ProviderHealthStatus: ...

    def truncate_for_limit(self, text: str) -> str:
        """Provider-specific truncation. Default: simple word-boundary cut at char_limit."""
        if len(text) <= self.char_limit:
            return text
        return text[:self.char_limit - 1] + "…"

    def split_into_thread(self, text: str) -> List[str]:
        """Provider-specific thread-splitting. Default: split on paragraph + char limit."""
        ...

    async def parse_inbound_webhook(self, headers, body) -> Optional[InboundEvent]:
        return None
```

## Deliverables — Provider 1 — Bluesky (AT Protocol)

**Effort**: 3 days
**Library**: `atproto` (community-maintained, kept current with Bluesky team contributions)

### Auth

App password (created in Bluesky settings → App passwords). Per-tenant.

### Capabilities

- `social.post_status` — character limit 300
- `social.reply` — supports threaded replies
- `social.repost` (Bluesky calls this "repost")
- `social.follow`
- `social.media_upload` — image + video supported
- `social.receive_webhook` — Bluesky has firehose; webhooks via 3rd-party services

### YAML

```yaml
name: bluesky
channel: social
display_name: "Bluesky"
status: complete

capabilities:
  - social.post_status
  - social.reply
  - social.repost
  - social.follow
  - social.media_upload
  - social.threading

required_secrets:
  - bluesky_handle           # e.g. "hipster.bsky.social"
  - bluesky_app_password

config_schema:
  default_visibility: { type: string, default: "public", enum: ["public"] }   # Bluesky is public-by-default

supported_purposes: [public_announcement, brand_voice, community]

cost_model:
  unit: per_post
  estimated_cost_usd: 0.0    # Bluesky is free

rate_limits:
  per_hour: 5000             # generous; tunable
  per_day: 11_666

char_limit: 300

compliance:
  - public_content
  - bluesky_community_guidelines
```

### Implementation notes

- Bluesky's text supports facets (mentions, links) — needs proper byte-position calculation for non-ASCII text.
- Image uploads are 2-step: upload blob → reference in post.
- Quote-posts vs reposts: distinct; map our `boost_or_repost` to repost; quote-posts are a separate `quote_status` method (optional bonus).

## Deliverables — Provider 2 — Mastodon (direct API)

**Effort**: 2 days
**Library**: `Mastodon.py`

### Why this is separate from ActivityPub

The Phase 2 ActivityPub agent tooling federates with Mastodon at the protocol level — works for basic posting / replying. **The Mastodon-direct provider is for tenants who want native Mastodon features**: polls, content warnings (CW), instance-specific settings, scheduled posts, hashtag suggestions.

For most tenants: ActivityPub is enough. For tenants centered on a specific Mastodon instance (e.g. a tenant whose social presence is rooted on a single instance and who wants polls / scheduled posts / instance-specific features), direct API is richer.

### Auth

OAuth via instance-specific app registration. Per-instance, per-tenant.

### Capabilities

- All ActivityPub equivalents PLUS:
- `social.poll` — Mastodon polls
- `social.content_warning` — first-class CW field
- `social.scheduled_post`
- `social.hashtag_subscribe`

### YAML

```yaml
name: mastodon
channel: social
display_name: "Mastodon (direct API)"
status: complete

capabilities:
  - social.post_status
  - social.reply
  - social.boost
  - social.follow
  - social.media_upload
  - social.threading
  - social.content_warning
  - social.poll
  - social.scheduled_post

required_secrets:
  - mastodon_instance_url    # e.g. "https://hipster.social"
  - mastodon_access_token

config_schema:
  default_visibility: { type: string, default: "public", enum: ["public", "unlisted", "followers", "direct"] }
  default_language: { type: string, optional: true }

supported_purposes: [public_announcement, fediverse_native, community]

cost_model:
  unit: per_post
  estimated_cost_usd: 0.0

rate_limits:
  per_hour: 300              # instance default; tunable
  per_day: varies

char_limit: 500              # default; some instances raise this to 5000+

compliance:
  - instance_community_guidelines   # honor the specific instance's rules
```

### Implementation notes

- Per-instance character limit varies — query at provider init via `/api/v1/instance` and store.
- Visibility levels are first-class: public, unlisted, followers-only, direct. Pass through.
- Content warnings are a first-class field (`spoiler_text`).

## Deliverables — Provider 3 — X / Twitter

**Effort**: 3-5 days
**Library**: `tweepy`

### Auth

OAuth 2.0 with PKCE for new accounts. OAuth 1.0a for legacy. **Commercial tier required for posting** (X charges for write API access).

### Capabilities

- `social.post_status` — character limit 280 (free tier) or 25,000 (X Premium)
- `social.reply`
- `social.repost` (retweet)
- `social.quote_status`
- `social.like`
- `social.media_upload` — image + video + GIF
- `social.thread` — thread-splitting for posts > char_limit

### YAML

```yaml
name: x_twitter
channel: social
display_name: "X (Twitter)"
status: complete

capabilities:
  - social.post_status
  - social.reply
  - social.repost
  - social.quote_status
  - social.like
  - social.media_upload
  - social.threading

required_secrets:
  - x_oauth2_client_id
  - x_oauth2_client_secret
  - x_oauth2_access_token
  - x_oauth2_refresh_token

config_schema:
  api_tier: { type: string, default: "basic", enum: ["free", "basic", "pro", "enterprise"] }

supported_purposes: [public_announcement, brand_voice, community]

cost_model:
  unit: per_month_subscription   # X charges per tier, not per post
  api_tier_cost_usd:
    free: 0
    basic: 100
    pro: 5000
    enterprise: 42_000

rate_limits:
  # Per X API v2 documented limits — varies wildly by tier
  free_per_month_posts: 1500
  basic_per_month_posts: 50_000
  pro_per_month_posts: 1_000_000

char_limit: 280              # tier-dependent; Premium raises to 25_000

compliance:
  - x_developer_agreement
  - public_content
```

### Implementation notes

- The free-tier write API has 1500 posts/month limit; track against this in rate limits.
- Auto-thread-split for posts over char_limit if `auto_thread: true` configured.
- X's API tier system is a moving target — keep the cost_model + rate_limits configurable per tenant.
- Be defensive about API changes — X has changed terms multiple times in recent years.

## Deliverables — Provider 4 — LinkedIn

**Effort**: 3-5 days
**Library**: Direct REST + `httpx` (no good Python SDK)

### Auth + critical lead-time

OAuth 2.0. **LinkedIn requires Marketing Developer Platform partner approval for posting** — 2-4 weeks lead time. Start the application during Phase 0.

Once approved, tenants can connect their LinkedIn accounts via standard OAuth.

### Capabilities

- `social.post_status` — character limit 3,000
- `social.media_upload` — image + video + document (LinkedIn-specific)
- `social.repost` (LinkedIn's "share")
- `social.reaction` — LinkedIn-specific reactions

### YAML

```yaml
name: linkedin
channel: social
display_name: "LinkedIn"
status: incomplete
missing:
  - linkedin_marketing_developer_platform_approval

capabilities:
  - social.post_status
  - social.media_upload
  - social.repost

required_secrets:
  - linkedin_oauth_client_id
  - linkedin_oauth_client_secret
  - linkedin_oauth_access_token
  - linkedin_oauth_refresh_token
  - linkedin_organization_urn   # for posting as a Page rather than a User

config_schema:
  post_as: { type: string, default: "organization", enum: ["organization", "user"] }

supported_purposes: [professional, brand_voice, b2b]

cost_model:
  unit: per_post
  estimated_cost_usd: 0.0

rate_limits:
  per_day: 100               # LinkedIn UGC API daily quota

char_limit: 3000

compliance:
  - linkedin_marketing_developer_platform_terms
  - public_content
```

### Implementation notes

- Posting as a Company Page vs User Profile is a meaningful distinction; configure per-tenant.
- LinkedIn's UGC Posts API is the new standard; old Share API is deprecated.
- Rich media (article carousels, native video) has separate upload flows.
- No real-time webhook for replies — polling required for engagement.

## Deliverables — Provider 5 — Threads (Meta)

**Effort**: 3 days
**Library**: Direct REST (Meta Graph for Threads)

### Auth

Meta OAuth, similar to Facebook/Instagram. Threads API requires app review for posting access (1-2 weeks lead time).

### Capabilities

- `social.post_status` — character limit 500
- `social.reply`
- `social.repost`
- `social.media_upload` — image + video

### YAML

```yaml
name: threads
channel: social
display_name: "Threads (Meta)"
status: incomplete
missing:
  - meta_app_review_for_threads_api

capabilities:
  - social.post_status
  - social.reply
  - social.repost
  - social.media_upload

required_secrets:
  - threads_meta_app_id
  - threads_meta_app_secret
  - threads_long_lived_access_token

config_schema:
  threads_user_id: { type: string, required: true }

supported_purposes: [public_announcement, brand_voice]

cost_model:
  unit: per_post
  estimated_cost_usd: 0.0

rate_limits:
  per_day: 250

char_limit: 500

compliance:
  - meta_platform_terms
  - public_content
```

## Deliverables — `post_status_update` MCP tool with fan-out

```python
@mcp_tool(
    name="post_status_update",
    description=(
        "Publish a public-facing status update across all configured social platforms. "
        "Default behavior: fan out to every provider in the tenant's social_post config. "
        "Use 'providers' to override which platforms receive this post."
    ),
)
async def post_status_update(
    self,
    *,
    text: str,
    visibility: Literal["public", "unlisted", "followers", "direct"] = "public",
    in_reply_to: Optional[Dict[str, str]] = None,   # {provider: status_id} per-provider
    media_urls: Optional[List[str]] = None,
    content_warning: Optional[str] = None,
    providers: Optional[List[str]] = None,           # explicit override of fan-out
    fail_mode: Literal["best_effort", "all_or_nothing"] = "best_effort",
    agent_id: Optional[int] = None,
    ecosystem_id: Optional[int] = None,
) -> Dict[str, Any]:
    """
    Returns:
        {
            "results": [
                {"provider": "bluesky", "status": "success", "status_id": "...", "url": "..."},
                {"provider": "mastodon", "status": "success", ...},
                {"provider": "x_twitter", "status": "failed", "error": "rate_limited"},
            ],
            "summary": {"posted": 2, "failed": 1, "skipped": 0}
        }
    """
```

### Fan-out routing

Configured per tenant:

```yaml
ecosystem.settings.comms_preferences.social_post:
  pattern: fanout
  providers: [fediverse_hipster, bluesky_main, mastodon_direct, x_twitter, threads]
  options:
    truncation: per_provider     # apply each provider's char limit independently
    fail_mode: best_effort
```

The router resolves the provider list, calls each in parallel via `asyncio.gather`, aggregates results.

### Per-provider truncation strategy

Three options per tenant:

- `per_provider` (default) — each provider truncates to its own limit independently.
- `most_restrictive` — truncate to the smallest limit across all enabled providers (Bluesky's 300 if enabled).
- `thread_split` — providers that support threading get a thread; ones that don't, truncate.

## Library / dependency choices

| Component | Library | Notes |
|---|---|---|
| Bluesky | `atproto` | Community-maintained; closest to "official" |
| Mastodon | `Mastodon.py` | Mature, multi-instance support |
| X / Twitter | `tweepy` | Handles tier-rate-limit complexity |
| LinkedIn | direct REST + `httpx` | No good Python SDK exists |
| Threads | direct REST + `httpx` | Meta Graph for Threads is REST-based |
| Async fan-out | stdlib `asyncio.gather` | No new dep |

## Test strategy

- **Unit per provider**: stubbed HTTP, verify request shaping, signature verification.
- **Integration per provider**: real test account in sandbox or test instance.
- **Fan-out integration**: tenant configured with 3 providers; one post → 3 dispatches; verify aggregate result.
- **Truncation tests**: long text → verify each provider receives correctly truncated text.
- **Smoke per provider**: `tests/smoke_test_social_<provider>.py`.

## Lead-time items (start during Phase 0)

| Item | Lead time |
|---|---|
| LinkedIn Marketing Developer Platform | 2-4 weeks |
| Meta Threads API app review | 1-2 weeks |
| X / Twitter API tier subscription | 1-2 days (just billing) |

## Estimate breakdown

| Item | Effort |
|---|---|
| `BaseSocialProvider` abstraction + factory + fan-out routing integration | 1 day |
| Bluesky provider | 3 days |
| Mastodon-direct provider | 2 days |
| X / Twitter provider | 4 days |
| LinkedIn provider | 4 days (gated on partner approval) |
| Threads provider | 3 days (gated on app review) |
| `post_status_update` MCP tool | 1 day |
| Truncation + thread-split logic | 1 day |
| Tests (unit + integration + smoke per provider) | 2 days |
| **Total** | **~21 days** |

If gated providers (LinkedIn, Threads) ship `incomplete` and the others go first, **~14 days** focused work in Phase 4.

## Open questions

- **Per-tenant social-post identity**: should agents post as the tenant's brand account, or have their own per-agent social accounts? Phase 4 spec assumes brand account (matches Phase 2 ActivityPub model). Per-agent identities would be a follow-up.
- **Cross-platform engagement aggregation**: when a reply lands on X for a post that fanned out to 5 platforms, should it be visible alongside the Mastodon replies in one unified inbox? Out of scope for Phase 4 — it's an analytics/inbox project.
- **Bluesky vs ActivityPub overlap**: Mastodon-via-ActivityPub (Phase 2) covers most fediverse cases. Mastodon-direct (Phase 4) is for advanced features. Some tenants might want only ActivityPub and skip Phase 4 entirely. Document the tradeoffs in tenant-config docs.

## What ships incomplete

- **LinkedIn** — likely `incomplete; missing: [marketing_developer_platform_approval]` until partner approval lands.
- **Threads** — `incomplete; missing: [meta_app_review_for_threads_api]` until Meta app review.
- **X-tier integration** — code works against any tier; tenant has to subscribe to a paid tier separately. Document that the `free` tier is severely rate-limited (1500 posts/month) so most production tenants need at least `basic` ($100/mo).
