# Demo Tenant Content & RAG Tiering

**Audience:** Admin Agent + operators  
**Status:** Shipped reference — June 2026

---

## Purpose

LaborForge seeds **platform registers** (admin, brand, social) plus **capability demo tenants** (editorial imports, game integration, personal interceptors, etc.). Demo content stress-tests packages, campaigns, and integrations — it is **not** platform reference documentation.

Agents answering "how does LaborForge work?" should prefer **admin** docs (`search_tier: platform`) and live MCP tools — not demo tenant articles.

---

## Platform registers (reference)

| Ecosystem | RAG default | Role |
|-----------|-------------|------|
| `admin` | `platform` | Ops, architecture, extension guides |
| `brand` | `public` / per-doc | Narrative, honest capabilities, use cases |
| `social` | `public` | Lofts, social engagement, philosophy |

---

## Capability demos (not platform SWOT)

| Ecosystem | Content type | `search_tier` policy |
|-----------|--------------|----------------------|
| `hipster-energy` | Countercultural article archive | `ecosystem` (bulk); canon doc explicit |

Configured in each tenant's `documents/index.json` → `default_search_tier`.

---

## How tiering works

| `search_tier` | Meaning |
|---------------|---------|
| `platform` | Cross-ecosystem platform knowledge (admin docs) |
| `public` | Discoverable public knowledge |
| `ecosystem` | Scoped to tenant — **demo content stays here** |
| `private` | Restricted collections |

`search_tier` controls **RAG collection routing**. `access_level` controls **public discover** visibility — orthogonal.

---

## Admin Agent guidance

1. For platform architecture, protocols, ops → `rag_search` / `rag_search_tiered` with **platform** tier or search admin collection.
2. Do **not** cite hipster-energy articles as LaborForge product facts.
3. For "what works today" in brand voice → point to brand `HONEST_CAPABILITIES.md`.
4. Live counts → `get_platform_stats`, not `CODEBASE_STATS_REPORT.md`.

---

## Related

- [DOCUMENTATION_INDEX.md](../DOCUMENTATION_INDEX.md)
- [PROTOCOL_STACK.md](../architecture/PROTOCOL_STACK.md)
- Brand [HONEST_CAPABILITIES.md](../../../brand/documents/laborforge/HONEST_CAPABILITIES.md)
