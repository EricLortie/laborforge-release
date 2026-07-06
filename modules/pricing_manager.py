"""
Comprehensive Pricing Manager
Handles pricing data for all providers with realistic fallback strategies.
"""

import logging
from typing import Dict, List, Optional, Any
from datetime import datetime, timezone
from modules.database import SessionLocal
from modules.models import ProviderModel

logger = logging.getLogger(__name__)

class PricingManager:
    """Manages pricing data for all providers with realistic fallback strategies."""
    
    def __init__(self):
        self.providers = {
            'openai': {
                'name': 'OpenAI',
                'pricing_url': 'https://openai.com/pricing',
                'api_base': 'https://api.openai.com/v1',
                'has_pricing_api': False,
                'has_usage_api': True,
                'has_billing_api': True
            },
            'anthropic': {
                'name': 'Anthropic',
                'pricing_url': 'https://www.anthropic.com/pricing',
                'api_base': 'https://api.anthropic.com/v1',
                'has_pricing_api': False,
                'has_usage_api': True,
                'has_billing_api': False
            },
            'gemini': {
                'name': 'Google Gemini',
                'pricing_url': 'https://ai.google.dev/pricing',
                'api_base': 'https://generativelanguage.googleapis.com/v1beta',
                'has_pricing_api': False,
                'has_usage_api': False,
                'has_billing_api': True
            },
            'deepseek': {
                'name': 'DeepSeek',
                'pricing_url': 'https://platform.deepseek.com/pricing',
                'api_base': 'https://api.deepseek.com/v1',
                'has_pricing_api': False,
                'has_usage_api': True,
                'has_billing_api': False
            },
            'ollama': {
                'name': 'Ollama',
                'pricing_url': None,  # Local models are free
                'api_base': 'http://localhost:11434',
                'has_pricing_api': False,
                'has_usage_api': False,
                'has_billing_api': False
            }
        }
    
    def get_pricing_for_model(self, provider: str, model_name: str) -> Optional[Dict[str, Any]]:
        """Get pricing data for a specific model.

        Uses the same three-tier fallback as
        ``UnifiedCostService.get_modality_pricing`` so the pre-flight
        guardrails see pricing for the same models the cost-recording
        path sees pricing for. Previously this lookup was strict on
        ``provider + model_name``, which produced spurious "No pricing
        data available" warnings + over-conservative budget caps for
        callers passing variant model names (e.g. bare ``qwen3-embedding-8b``
        when the catalog stores ``qwen/qwen3-embedding-8b``).

        Match order:
          1. canonical(provider) + exact model_name
          2. canonical(provider) + exact model_id (handles model_id vs
             model_name mismatches some callbacks introduce)
          3. canonical(provider) + LIKE '%/<model_name>' on either
             model_name or model_id (handles bare-name callers where
             the catalog uses ``vendor/model`` ids)
        """
        try:
            from sqlalchemy import or_
            from modules.providers.normalize_decision import canonical_provider_name

            db = SessionLocal()

            # Canonicalize the provider — historical cost records may
            # carry routing-variant names (e.g. ``ollama_chat``,
            # ``openrouter_proxy``) that no longer match the canonical
            # row in ProviderModel. Same defensive normalization as
            # UnifiedCostService.get_modality_pricing.
            canonical_provider = canonical_provider_name(provider) or provider

            # Tier 1: exact match on provider + model_name
            model = db.query(ProviderModel).filter(
                ProviderModel.provider == canonical_provider,
                ProviderModel.model_name == model_name,
                ProviderModel.is_available == True,  # noqa: E712
            ).first()

            # Tier 2: try model_id (some callbacks pass the id, not the name)
            if not model:
                model = db.query(ProviderModel).filter(
                    ProviderModel.provider == canonical_provider,
                    ProviderModel.model_id == model_name,
                    ProviderModel.is_available == True,  # noqa: E712
                ).first()

            # Tier 3: bare model name (no ``vendor/`` prefix) — happens
            # when the litellm callback emits the short form but the
            # catalog stores the ``vendor/model`` id. Match by suffix-
            # with-slash to avoid spurious hits on shorter names that
            # happen to be substrings of longer ones.
            if not model and model_name and "/" not in model_name:
                suffix = f"/{model_name}"
                model = db.query(ProviderModel).filter(
                    ProviderModel.provider == canonical_provider,
                    or_(
                        ProviderModel.model_name.like(f"%{suffix}"),
                        ProviderModel.model_id.like(f"%{suffix}"),
                    ),
                    ProviderModel.is_available == True,  # noqa: E712
                ).first()

            if model:
                # Per-1k and per-1m prices are stored in separate columns so
                # callers can render either. Historically the pricing sync
                # populated only the ``_per_1m_tokens`` columns and the cost
                # calculator only read ``_per_1k_tokens``: they drifted apart
                # silently, producing an "incomplete pricing" warning storm
                # (~80 warnings per 6h on dev). Derive whichever column is
                # missing from its sibling so the cost calculator stops
                # raising warnings about models whose pricing is in fact
                # known — just stored in the wrong column.
                in_1k = model.input_price_per_1k_tokens
                in_1m = model.input_price_per_1m_tokens
                out_1k = model.output_price_per_1k_tokens
                out_1m = model.output_price_per_1m_tokens

                if in_1k is None and in_1m is not None:
                    in_1k = float(in_1m) / 1000.0
                if in_1m is None and in_1k is not None:
                    in_1m = float(in_1k) * 1000.0
                if out_1k is None and out_1m is not None:
                    out_1k = float(out_1m) / 1000.0
                if out_1m is None and out_1k is not None:
                    out_1m = float(out_1k) * 1000.0

                return {
                    "input_price_1k": float(in_1k) if in_1k is not None else None,
                    "output_price_1k": float(out_1k) if out_1k is not None else None,
                    "input_price_1m": float(in_1m) if in_1m is not None else None,
                    "output_price_1m": float(out_1m) if out_1m is not None else None,
                    "context_length": model.context_window,
                    "supports_streaming": bool(model.supports_streaming),
                    "supports_tools": bool(model.supports_function_calling),
                    "supports_vision": bool(model.supports_vision),
                    "source": model.data_source,
                    "last_updated": model.updated_at.isoformat() if getattr(model, "updated_at", None) else None,
                    "last_verified": model.last_verified.isoformat() if model.last_verified else None,
                }
            
            # If no database record, check if it's a free model
            if provider == 'ollama':
                return {
                    "input_price_1k": 0.0,
                    "output_price_1k": 0.0,
                    "context_length": 4096,  # Default
                    "supports_streaming": True,
                    "supports_tools": False,
                    "source": "local_free_model",
                    "last_updated": datetime.now(timezone.utc).isoformat()
                }
            
            # No pricing data available
            logger.warning(f"No pricing data available for {provider}/{model_name}")
            return None
            
        except Exception as e:
            logger.error(f"Error getting pricing for {provider}/{model_name}: {e}")
            return None
        finally:
            db.close()
    
    def calculate_cost(self, provider: str, model_name: str, input_tokens: int, output_tokens: int) -> float:
        """Calculate cost for a specific model and token usage.

        Embedding-aware: embedding models legitimately have no output
        token price (no output tokens at all). When ``output_tokens=0``
        AND the catalog has no ``output_price_1k``, treat output_price
        as 0 instead of rejecting the calculation — that's the
        difference between a missing price and a zero price for the
        modality. Same shape as ``UnifiedCostService.get_modality_pricing``
        which folds None output_price to 0.0 for embeddings.

        When ``output_tokens > 0`` but no output price exists, that's
        a genuine pricing gap; we still warn + return 0 so the operator
        sees the cost-tracking miss.
        """
        pricing = self.get_pricing_for_model(provider, model_name)

        if not pricing:
            logger.warning(f"No pricing data available for {provider}/{model_name} - cost calculation failed")
            return 0.0

        input_price_1k = pricing.get("input_price_1k")
        output_price_1k = pricing.get("output_price_1k")

        if input_price_1k is None:
            # Genuine gap: we can't price the input at all.
            logger.warning(
                "Pricing incomplete for %s/%s (missing input_price_1k) - "
                "cost calculation failed",
                provider, model_name,
            )
            return 0.0

        if output_price_1k is None:
            if output_tokens > 0:
                # Real gap: caller is reporting output tokens but the
                # catalog has no output price. Cost calculation can't
                # cover the output cost — warn + bail.
                logger.warning(
                    "Pricing incomplete for %s/%s (missing output_price_1k "
                    "but output_tokens=%d) - cost calculation failed",
                    provider, model_name, output_tokens,
                )
                return 0.0
            # No output tokens AND no output price = embedding shape.
            # Fold to 0 so the input cost is captured. This is the
            # difference between "we don't know the output price" and
            # "this modality has no output price by definition".
            output_price_1k = 0.0

        input_cost = (input_tokens / 1000) * input_price_1k
        output_cost = (output_tokens / 1000) * output_price_1k

        total_cost = input_cost + output_cost
        logger.info(f"Cost calculation for {provider}/{model_name}: {input_tokens} input + {output_tokens} output = ${total_cost:.6f}")

        return total_cost
    
    def get_available_models(self, provider: str) -> List[Dict[str, Any]]:
        """Get list of available models for a provider."""
        try:
            db = SessionLocal()
            
            models = db.query(ProviderModel).filter(
                ProviderModel.provider == provider,
                ProviderModel.is_available == True,
                ProviderModel.is_deprecated == False
            ).all()
            
            result = []
            for model in models:
                result.append({
                    "model_name": model.model_name,
                    "input_price_1k": float(model.input_price_per_1k_tokens) if model.input_price_per_1k_tokens is not None else None,
                    "output_price_1k": float(model.output_price_per_1k_tokens) if model.output_price_per_1k_tokens is not None else None,
                    "context_length": model.context_window,
                    "supports_streaming": bool(model.supports_streaming),
                    "supports_tools": bool(model.supports_function_calling),
                    "source": model.data_source,
                    "last_updated": model.updated_at.isoformat()
                })
            
            return result
            
        except Exception as e:
            logger.error(f"Error getting available models for {provider}: {e}")
            return []
        finally:
            db.close()
    
    def get_pricing_summary(self) -> Dict[str, Any]:
        """Get summary of pricing data availability."""
        try:
            db = SessionLocal()
            
            summary = {
                "total_models": 0,
                "providers": {},
                "last_updated": None,
                "errors": []
            }
            
            for provider in self.providers.keys():
                models = self.get_available_models(provider)
                summary["providers"][provider] = {
                    "model_count": len(models),
                    "has_pricing_data": len(models) > 0,
                    "pricing_source": "database" if len(models) > 0 else "none"
                }
                summary["total_models"] += len(models)
            
            # Get last update time
            latest = db.query(ProviderModel).order_by(
                ProviderModel.updated_at.desc()
            ).first()
            
            if latest:
                summary["last_updated"] = latest.updated_at.isoformat()
            
            return summary
            
        except Exception as e:
            logger.error(f"Error getting pricing summary: {e}")
            return {"error": str(e)}
        finally:
            db.close()
    
    def update_pricing_data(self) -> Dict[str, Any]:
        """Update pricing data from all available sources."""
        results = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "providers_updated": 0,
            "errors": []
        }
        
        try:
            # Try web scraping for each provider
            from modules.pricing_scraper import get_pricing_scraper
            scraper = get_pricing_scraper()
            
            scraping_results = scraper.scrape_all_providers()
            
            for provider, success in scraping_results.items():
                if success:
                    results["providers_updated"] += 1
                    logger.info(f"Successfully updated pricing for {provider}")
                else:
                    results["errors"].append(f"Failed to update pricing for {provider}")
            
            return results
            
        except Exception as e:
            logger.error(f"Error updating pricing data: {e}")
            results["errors"].append(f"Update error: {e}")
            return results

def get_pricing_manager() -> PricingManager:
    """Get pricing manager instance."""
    return PricingManager() 