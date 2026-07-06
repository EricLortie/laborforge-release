# Launch model tiers

This is the durable description of which LLMs back which agents at launch
and why. Updated 2026-05-23 to replace the inclusionai/ling-2.6-flash
default with the DeepSeek V4 family + Sonnet 4.6 as a frontier escape
hatch.

The actual configuration lives in:

- `imports/packages/platform/ecosystems/admin/ecosystem.yaml` —
  `model_config.text_generation` sets the platform-wide Tier 1 default
  with a fallback cascade. All other ecosystems inherit it.
- `imports/packages/agents/<agent>/agent.yaml` — `settings.model_config.
  text_generation` overrides per-agent. Only Tier 0 and Tier 2 agents
  have overrides; Tier 1 agents inherit cleanly.

## The tier table

| Tier | Use | Model | $/M in | $/M out | Ctx | Agents |
|---|---|---|---|---|---|---|
| 0 — Frontier | Structured judgment + persona retention where quality compounds downstream | `anthropic/claude-sonnet-4.6` (via openrouter) | $3.00 | $15.00 | 1M | Auditor |
| 1 — Working | Everything operational: facilitators, ecosystem primaries, simulation agents, system agents that need to be capable but not frontier-grade. Also Ethicist + Robopsychologist (formerly Tier 0) | `deepseek/deepseek-v4-pro` (via openrouter) | $0.435 | $0.870 | 1M | Everyone except Auditor (56 agents) |
| 2 — Background | High-volume, formulaic work — bulk summarization, classification, structured tool outputs | `deepseek/deepseek-v4-flash` (via openrouter) | $0.10 | $0.20 | 1M | Summarizer, Bot, Toolbox, Mem, Ontologist, Curator |

Fallback chain on the Tier 1 default (fires only when the primary's
circuit breaker opens):

1. `deepseek/deepseek-v4-pro` (primary)
2. `google/gemini-3.1-flash-lite` — $0.25/$1.50, 1M ctx, vision
3. `moonshotai/kimi-k2.6` — $0.73/$3.49, 262k ctx, last-resort

## Why these three

**Tier 1 = DeepSeek V4 Pro.** Output pricing at $0.870/M means cost
scales sub-linearly as agents actually start having multi-turn
conversations (post-launch goal). At the realistic 25k-input /
1.25k-output envelope, V4-pro is ~$0.012/turn — ~10x cheaper than
Sonnet 4.6 at comparable working-tier quality. The output efficiency is
the key feature: kimi-k2.6 was $0.73/$3.49 (good but output-heavy);
gemini-3.1-flash-lite is $0.25/$1.50 (cheaper input but expensive
output). V4-pro splits the difference and gets more competitive as
conversations get healthier.

**Tier 0 = Sonnet 4.6.** Reserved for Auditor: work that gets read and
acted on by other agents (Auditor's reports), where Sonnet's persona
retention under long context and structured-output discipline are the
differentiators. Adding more agents to Tier 0 is fine but each one is
~7x the per-turn cost — pay the premium only where quality compounds.

**History note (May 2026):** Ethicist + Robopsychologist were originally
on Tier 0 alongside Auditor. The post-reset audit showed the consent-
onboarding workflow (which routes through both of them, 7 stages each
× ~50 pending agents) spent $12.58 on Sonnet 4.6 calls in a 3-hour
window — an empirical ~6x premium over Tier 1 for marginal quality
lift on the structured consent-decision output. Both moved to Tier 1.
The platform's identity-coherence integrity check did not, in practice,
flag drift on V4 Pro for those two roles. If drift re-emerges, the
override is a 4-line YAML add per agent — see "How to change a tier
assignment" below.

**Tier 2 = DeepSeek V4 Flash.** Summarizer alone runs ~200 calls per
reset window and ~30k output tokens per cycle; halving the output
price ($0.20 vs Gemini Flash Lite's $1.50, vs GLM-4.7-flash's $0.40)
is real money at platform volume. The same model serves background
classifier / tool-output agents whose work is structured and short.

## Estimated monthly spend

At expected steady-state launch volume (60 active agents, ~4B input
tokens, ~150M output tokens per month):

| Tier | Volume share | Monthly cost |
|---|---|---|
| Tier 0 (Sonnet 4.6 — Auditor only) | 2% / 2% | $240 + $45 = **$285** |
| Tier 1 (V4-pro — incl. Ethicist + Robopsychologist) | 73% / 73% | $1,270 + $95 = **$1,365** |
| Tier 2 (V4-flash) | 25% / 25% | $100 + $7.50 = **$108** |
| Embeddings (qwen3) | unchanged | ~$5 |
| **Total** | | **~$2,134/month** |

Comparable plans for reference: all-on-Sonnet ≈ $14,500/mo. The
previous (kimi-k2.6 + ling) mix at projected volume ≈ $4,000–5,000/mo
including the cost of stalled retries.

## How to change a tier assignment

To promote an agent from Tier 1 to Tier 0:

```yaml
# imports/packages/agents/<slug>/agent.yaml
settings:
  model_config:
    text_generation:
      # Tier 0 (frontier). See docs/architecture/LAUNCH_MODELS.md.
      provider: openrouter
      model: anthropic/claude-sonnet-4.6
```

To demote to Tier 2:

```yaml
settings:
  model_config:
    text_generation:
      # Tier 2 (background). See docs/architecture/LAUNCH_MODELS.md.
      provider: openrouter
      model: deepseek/deepseek-v4-flash
```

To put an agent back on Tier 1 (default): remove the
`settings.model_config.text_generation` block entirely. The agent will
inherit the platform default via the cascading config resolver.

**Do NOT** pin agents at the top level with `provider:` / `model:`
fields anymore — those are the "hanging model pin" pattern that
caused the May 2026 launch break. The agent.yaml schema still accepts
those keys for backward compatibility but they should not be set on
new packages; the seed loader honors them via the legacy fallback in
`_get_agent_model` (text_generation only).

## When to re-evaluate

The choice of which model serves Tier 1 is provider-dependent and gets
stale fast. Trigger a re-evaluation when:

- A new generation of a frontier-cost model launches with a 2x+ cost
  improvement at comparable quality (most recently DeepSeek V4, which
  replaced V3.2 at materially better pricing).
- A platform-level provider sees sustained rate-limit / availability
  problems for the model the platform is running (the May 2026 launch
  break was exactly this for inclusionai/ling-2.6-flash).
- Per-call cost begins to dominate other operational costs at observed
  steady-state volume — meaning the model choice has become the
  load-bearing decision and is worth re-litigating.

Update this doc when the choice changes; the price tables go stale
fast, but the *reasoning* about why each tier exists is durable.

## Related

- `modules/providers/unified_model_resolver.py` — implements the
  cascading-fallback resolution path. The `_add_model_config_candidates`
  helper reads the `{primary, fallbacks}` shape used in
  `admin/ecosystem.yaml`.
- `feedback_check_chat_provider_health_before_reset.md` (operator
  memory) — pre-reset checklist: don't reseed against a degraded
  chat provider; 40/63 agents will get stuck inactive.
