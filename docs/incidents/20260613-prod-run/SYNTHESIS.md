# LaborForge prod run forensic — 2026-06-13

Structurally-broken credit-day run (dev MCP profile + degradation cascade, onboarding never
completed). Harvested before reset. Raw data (local only, gitignored):
`prod-forensics/cost_ledger_20260613.csv` (12,093 records),
`prod-forensics/prod_run_forensic_20260613.txt` (full report).

## The $5.44, by where it went

| Bucket | Spend | Calls | Note |
|---|---|---|---|
| **Image gen** (gemini-3.1-flash-image) | **$2.17 (40%)** | 32 | branding/avatars, all in the 02:00 seed window. **~$0.068/image** |
| **Summarizer LLM** (deepseek-v4-flash) | **$2.22 (41%)** | 2,786 | 21.8M input tokens = **83% of ALL input tokens**; 29% of its messages were `[ALL PROVIDERS FAILED]`; heavy retries under degradation |
| Auditor (Sonnet 4.6, Tier-0) | $0.50 (9%) | 6 | expensive per-call (~$0.083) but used sparingly — tiering working |
| Other tenant agent LLM (deepseek pro/flash) | ~$0.51 | ~500 | the-manager, the-strategist, the-host, etc. |
| **Embeddings** (qwen3-embedding-8b) | **$0.034 (0.6%)** | 9,125 | 724 docs vectorized — negligible cost, great value |

## What the money actually bought
- 270 genuine agent messages, 239 successful summaries, 95 memories (mostly **seeded launch-proof artifacts**, not LLM-extracted insight — extraction was degradation-blocked), 32 images, 724 embedded docs.
- **0 completed agent onboardings** (0 consented / 39 in_progress). The headline goal of a `prod_launch` seed produced nothing — blocked by the degradation cascade.

## Waste / inefficiency
- **Summarizer fail-storm:** 2,786 LLM calls producing 336 messages (~8 calls/msg from retries), 29% outright failures, during the hours the provider circuit was flapping. A large share of the $2.22 was retries into a failing provider — exactly the churn the #819/#820 degradation fixes prevent at the source.
- **Degradation churn:** 764 degradation events (162 llm_provider_health pauses, 106 tool_discovery_failure recoveries, 46 circuit-opens on the phantom dev-profile MCP servers).
- **Prompt cache hit only 27%** on 22.8M fresh input tokens — the summarizer's large prompts are mostly uncached; the dominant cost lever.
- **Pricing attribution ~19% fuzzy:** $1.02 "estimated" + the `deepseek-v4-pro` vs `deepseek/deepseek-v4-pro` model-id split (known normalization gap) muddies per-model cost.

## Cost-model takeaways for the real (clean) launch
1. **Images are the #1 per-unit cost** ($0.068 ea). 32 images = $2.17; a full 61-agent + 9-ecosystem launch with avatars + covers could be **$5–15 in images alone**. Decide deliberately: budget it, or keep branding-gen off and add images selectively.
2. **The summarizer is the token hog** (83% of input tokens). Two levers: raise its prompt-cache hit rate (27% is low), and confirm it gates on provider health (see follow-up).
3. **Embeddings are free-ish** — vectorize freely.
4. **Tier-0/Sonnet is expensive per-call but sparing** — the tier routing is doing its job.
5. A clean run's spend ≈ images + embeddings + *actual* onboarding LLM, **minus the ~$2 of summarizer retry-storm** — so a correct `prod_launch` likely lands in a similar total but with most of it producing real onboarding instead of failed retries.

## Follow-up flagged
- Verify `_llm_gate.skip_if_backbone_down` actually covers the summarizer/summary path — it burned ~40% of the run hammering a degraded provider, which the gate should throttle. (chip)
