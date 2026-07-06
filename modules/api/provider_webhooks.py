"""
Provider Webhooks API

Webhook endpoints for receiving telemetry and trace data from LLM providers.
Currently supports:
- OpenRouter: OTLP-format broadcast webhooks for usage tracking

This module follows the existing webhook patterns (email_webhooks.py, communication_webhooks.py)
and is designed to be extensible for additional provider webhook integrations.
"""

import hmac
import logging
import os
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Header, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from modules.database import get_db
from modules.models import UnifiedCostRecord, Message, Conversation, Ecosystem, ProviderTelemetry
from modules.services.credential_service import UnifiedCredentialService
from modules.constants import ADMIN_ECOSYSTEM_ID

logger = logging.getLogger(__name__)
router = APIRouter()

# Admin ecosystem ID for credential lookup
ADMIN_ECOSYSTEM_ID = 1


def _get_openrouter_webhook_token(db: Session) -> str:
    """
    Get OpenRouter webhook bearer token from credential service or environment.

    OpenRouter sends custom headers configured in their dashboard. We expect:
    - Authorization: Bearer <token>

    Credential lookup order:
    1. Database (api:openrouter:webhook_token) via UnifiedCredentialService
    2. Environment variable (OPENROUTER_WEBHOOK_TOKEN)

    Returns:
        Bearer token string, or empty string if not configured
    """
    # Try credential service first (database)
    try:
        credential_service = UnifiedCredentialService(
            db,
            ecosystem_id=ADMIN_ECOSYSTEM_ID,
            allow_admin_fallback=True
        )
        secret_key = credential_service._api_key('openrouter', 'webhook_token')
        token = credential_service.provider.get_secret(secret_key)
        if token:
            logger.debug("OpenRouter webhook token loaded from credential service")
            return token
    except Exception as e:
        logger.debug(f"Could not load OpenRouter webhook token from credential service: {e}")

    # Fall back to environment variable
    env_token = os.getenv("OPENROUTER_WEBHOOK_TOKEN", "")
    if env_token:
        logger.debug("OpenRouter webhook token loaded from environment variable")
    return env_token


def _verify_bearer_token(
    authorization_header: Optional[str],
    expected_token: str
) -> bool:
    """
    Verify the Authorization: Bearer <token> header.

    Args:
        authorization_header: The Authorization header value
        expected_token: The expected bearer token

    Returns:
        True if the token matches, False otherwise
    """
    if not authorization_header or not expected_token:
        return False

    # Parse "Bearer <token>" format
    parts = authorization_header.split(" ", 1)
    if len(parts) != 2 or parts[0].lower() != "bearer":
        return False

    provided_token = parts[1]
    # Use constant-time comparison to prevent timing attacks
    return hmac.compare_digest(provided_token, expected_token)


# =============================================================================
# Pydantic Models for OTLP Trace Format
# =============================================================================

class OTLPAttribute(BaseModel):
    """Single attribute in OTLP format."""
    key: str
    value: Dict[str, Any]  # {"stringValue": "...", "intValue": 123, etc.}


class OTLPSpan(BaseModel):
    """Single span in OTLP format."""
    traceId: Optional[str] = None
    spanId: Optional[str] = None
    name: Optional[str] = None
    startTimeUnixNano: Optional[str] = None
    endTimeUnixNano: Optional[str] = None
    attributes: Optional[List[OTLPAttribute]] = None
    status: Optional[Dict[str, Any]] = None


class OTLPScopeSpans(BaseModel):
    """Scope spans container in OTLP format."""
    scope: Optional[Dict[str, Any]] = None
    spans: Optional[List[OTLPSpan]] = None


class OTLPResourceSpan(BaseModel):
    """Resource span container in OTLP format."""
    resource: Optional[Dict[str, Any]] = None
    scopeSpans: Optional[List[OTLPScopeSpans]] = None


class OTLPTracePayload(BaseModel):
    """Root OTLP trace payload from OpenRouter broadcast."""
    resourceSpans: Optional[List[OTLPResourceSpan]] = None


class OpenRouterBroadcastResult(BaseModel):
    """Response model for OpenRouter broadcast webhook."""
    status: str
    spans_processed: int
    records_created: int
    records_updated: int
    errors: List[str] = Field(default_factory=list)


# =============================================================================
# Helper Functions
# =============================================================================

def _extract_attribute_value(attr: OTLPAttribute) -> Any:
    """Extract the actual value from an OTLP attribute."""
    value_dict = attr.value

    # OTLP uses typed value wrappers
    if "stringValue" in value_dict:
        return value_dict["stringValue"]
    elif "intValue" in value_dict:
        return int(value_dict["intValue"])
    elif "doubleValue" in value_dict:
        return float(value_dict["doubleValue"])
    elif "boolValue" in value_dict:
        return value_dict["boolValue"]
    elif "arrayValue" in value_dict:
        return value_dict["arrayValue"]
    elif "kvlistValue" in value_dict:
        return value_dict["kvlistValue"]

    # Fallback: return the first non-empty value
    for key, val in value_dict.items():
        if val is not None:
            return val
    return None


def _attributes_to_dict(attributes: Optional[List[OTLPAttribute]]) -> Dict[str, Any]:
    """Convert OTLP attribute list to a simple dictionary."""
    if not attributes:
        return {}

    result = {}
    for attr in attributes:
        result[attr.key] = _extract_attribute_value(attr)
    return result


def _parse_gen_ai_attributes(attrs: Dict[str, Any]) -> Dict[str, Any]:
    """
    Parse gen_ai.* semantic convention attributes from OTLP span.

    Standard gen_ai attributes:
    - gen_ai.request.model: Model ID used
    - gen_ai.request.max_tokens: Max tokens requested
    - gen_ai.request.temperature: Temperature setting
    - gen_ai.usage.prompt_tokens: Input tokens
    - gen_ai.usage.completion_tokens: Output tokens
    - gen_ai.usage.total_tokens: Total tokens
    - gen_ai.response.finish_reason: Why the response ended

    OpenRouter-specific:
    - gen_ai.openrouter.generation_id: Unique generation ID
    - gen_ai.openrouter.cost_usd: Computed cost in USD
    - gen_ai.openrouter.provider_name: Underlying provider
    """
    parsed = {
        "model": attrs.get("gen_ai.request.model"),
        "provider_name": attrs.get("gen_ai.openrouter.provider_name"),
        "generation_id": attrs.get("gen_ai.openrouter.generation_id"),
        "input_tokens": attrs.get("gen_ai.usage.prompt_tokens"),
        "output_tokens": attrs.get("gen_ai.usage.completion_tokens"),
        "total_tokens": attrs.get("gen_ai.usage.total_tokens"),
        "cost_usd": attrs.get("gen_ai.openrouter.cost_usd"),
        "finish_reason": attrs.get("gen_ai.response.finish_reason"),
        "temperature": attrs.get("gen_ai.request.temperature"),
        "max_tokens": attrs.get("gen_ai.request.max_tokens"),
    }

    # Also capture any additional attributes for metadata
    parsed["raw_attributes"] = {
        k: v for k, v in attrs.items()
        if k.startswith("gen_ai.") or k.startswith("openrouter.")
    }

    return parsed


# =============================================================================
# OpenRouter Broadcast Webhook Endpoint
# =============================================================================

@router.post(
    "/webhooks/openrouter/broadcast",
    response_model=OpenRouterBroadcastResult,
    tags=["provider-webhooks"],
)
async def receive_openrouter_broadcast(
    request: Request,
    db: Session = Depends(get_db),
    authorization: Optional[str] = Header(None),
    x_test_connection: Optional[str] = Header(None, alias="X-Test-Connection"),
):
    """
    Receive OTLP-format broadcast traces from OpenRouter.

    OpenRouter can be configured to send telemetry data for all API calls
    made with a specific API key. This enables:
    - Real-time cost tracking without polling
    - Accurate token usage metrics
    - Generation-level audit trail

    The payload follows OpenTelemetry Protocol (OTLP) JSON format with
    gen_ai semantic convention attributes.

    Security:
    - Bearer token verification via Authorization header
    - Configure in OpenRouter dashboard Headers field: {"Authorization": "Bearer <token>"}

    Credential Sources (in order of precedence):
    1. Database: api:openrouter:webhook_token (via UnifiedCredentialService)
    2. Environment: OPENROUTER_WEBHOOK_TOKEN

    Configure the token in config/api_keys.yaml under openrouter.webhook_token
    """
    # Handle test connection request from OpenRouter
    if x_test_connection == "true":
        logger.info("[OpenRouter Broadcast] Test connection received")
        return OpenRouterBroadcastResult(
            status="ok",
            spans_processed=0,
            records_created=0,
            records_updated=0,
        )

    # Get webhook token from credential service (database) first, then env var fallback
    expected_token = _get_openrouter_webhook_token(db)

    # Verify bearer token if configured
    if expected_token:
        if not _verify_bearer_token(authorization, expected_token):
            logger.warning("OpenRouter webhook authorization failed")
            raise HTTPException(
                status_code=401,
                detail="Invalid or missing Authorization header"
            )
    else:
        logger.warning(
            "OpenRouter webhook token not configured - "
            "authorization verification disabled (set openrouter.webhook_token in api_keys.yaml)"
        )

    # Parse the payload
    try:
        payload_dict = await request.json()
        payload = OTLPTracePayload(**payload_dict)
    except Exception as e:
        logger.error(f"Failed to parse OpenRouter broadcast payload: {e}")
        raise HTTPException(
            status_code=400,
            detail="Invalid OTLP payload"
        )

    result = OpenRouterBroadcastResult(
        status="success",
        spans_processed=0,
        records_created=0,
        records_updated=0,
        errors=[],
    )

    if not payload.resourceSpans:
        logger.debug("OpenRouter broadcast: empty resourceSpans")
        return result

    # Get admin ecosystem for system-level records
    admin_ecosystem = db.query(Ecosystem).filter(Ecosystem.id == ADMIN_ECOSYSTEM_ID).first()
    admin_ecosystem_id = admin_ecosystem.id if admin_ecosystem else ADMIN_ECOSYSTEM_ID

    # Process each resource span
    for resource_span in payload.resourceSpans:
        if not resource_span.scopeSpans:
            continue

        for scope_span in resource_span.scopeSpans:
            if not scope_span.spans:
                continue

            for span in scope_span.spans:
                result.spans_processed += 1

                try:
                    # Extract attributes
                    attrs = _attributes_to_dict(span.attributes)
                    gen_ai = _parse_gen_ai_attributes(attrs)

                    # Skip spans without generation data
                    if not gen_ai.get("model"):
                        continue

                    # Log the trace for debugging
                    logger.info(
                        f"[OpenRouter Broadcast] generation_id={gen_ai.get('generation_id')} "
                        f"model={gen_ai.get('model')} "
                        f"tokens={gen_ai.get('total_tokens')} "
                        f"cost=${gen_ai.get('cost_usd')}"
                    )

                    # Try to correlate with existing message via generation_id or model+tokens
                    # OpenRouter's generation_id could be stored in message_metadata
                    generation_id = gen_ai.get("generation_id")

                    # Store as a provider telemetry record
                    # For now, create/update LLMCostRecord if we can correlate
                    # Otherwise, store in a new telemetry table (future enhancement)

                    await _process_generation_telemetry(
                        db=db,
                        gen_ai=gen_ai,
                        span=span,
                        ecosystem_id=admin_ecosystem_id,
                        result=result,
                    )

                except Exception as e:
                    error_msg = f"Failed to process span: {e}"
                    logger.error(error_msg, exc_info=True)
                    result.errors.append(error_msg)

    # Commit all changes
    try:
        db.commit()
    except Exception as e:
        db.rollback()
        logger.error(f"Failed to commit OpenRouter broadcast data: {e}")
        result.status = "partial"
        result.errors.append(f"Database commit failed: {e}")

    logger.info(
        f"[OpenRouter Broadcast] Processed {result.spans_processed} spans, "
        f"created {result.records_created}, updated {result.records_updated}"
    )

    return result


async def _process_generation_telemetry(
    db: Session,
    gen_ai: Dict[str, Any],
    span: OTLPSpan,
    ecosystem_id: int,
    result: OpenRouterBroadcastResult,
) -> None:
    """
    Process a single generation telemetry record from OpenRouter.

    This function:
    1. Attempts to correlate with existing Message records
    2. Updates LLMCostRecord if correlation found
    3. Creates standalone telemetry record if no correlation
    """
    generation_id = gen_ai.get("generation_id")
    model = gen_ai.get("model")
    input_tokens = gen_ai.get("input_tokens")
    output_tokens = gen_ai.get("output_tokens")
    total_tokens = gen_ai.get("total_tokens")
    cost_usd = gen_ai.get("cost_usd")

    # Try to find a matching message by checking message_metadata for generation_id
    # Note: This requires the generation_id to be stored during the original request
    correlated_message = None
    if generation_id:
        # Search for messages with this generation_id in metadata
        # Cast JSON to JSONB for containment query (JSON type doesn't support @>)
        from sqlalchemy import cast
        from sqlalchemy.dialects.postgresql import JSONB
        correlated_message = db.query(Message).filter(
            cast(Message.message_metadata, JSONB).contains({"openrouter_generation_id": generation_id})
        ).first()

    if correlated_message:
        # Update the existing message with telemetry data
        if input_tokens and not correlated_message.input_tokens:
            correlated_message.input_tokens = input_tokens
        if output_tokens and not correlated_message.output_tokens:
            correlated_message.output_tokens = output_tokens
        if total_tokens and not correlated_message.tokens_used:
            correlated_message.tokens_used = total_tokens

        # Update or create UnifiedCostRecord
        cost_record = db.query(UnifiedCostRecord).filter(
            UnifiedCostRecord.message_id == correlated_message.id,
            UnifiedCostRecord.modality == "llm"
        ).first()

        if cost_record:
            # Update with OpenRouter's authoritative cost data
            if cost_usd is not None:
                cost_record.cost_usd = Decimal(str(cost_usd))
                cost_record.pricing_status = "known"
                cost_record.pricing_source = "openrouter_broadcast"
            if input_tokens:
                cost_record.input_tokens = input_tokens
            if output_tokens:
                cost_record.output_tokens = output_tokens
            cost_record.request_metadata = cost_record.request_metadata or {}
            cost_record.request_metadata["openrouter_telemetry"] = gen_ai.get("raw_attributes", {})
            result.records_updated += 1
        else:
            # Create new cost record
            conv = correlated_message.conversation
            cost_record = UnifiedCostRecord(
                message_id=correlated_message.id,
                ecosystem_id=conv.ecosystem_id if conv else ecosystem_id,
                conversation_id=correlated_message.conversation_id,
                agent_id=conv.agent_id if conv else None,
                modality="llm",
                provider="openrouter",
                model_name=model,
                input_tokens=input_tokens,
                output_tokens=output_tokens,
                total_tokens=total_tokens,
                cost_usd=Decimal(str(cost_usd)) if cost_usd else None,
                pricing_status="known" if cost_usd else "unknown",
                pricing_source="openrouter_broadcast",
                request_metadata={"openrouter_telemetry": gen_ai.get("raw_attributes", {})},
            )
            db.add(cost_record)
            result.records_created += 1
    else:
        # No correlation found - store as standalone telemetry
        telemetry = ProviderTelemetry(
            provider="openrouter",
            generation_id=generation_id,
            model=model,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            total_tokens=total_tokens,
            cost_usd=Decimal(str(cost_usd)) if cost_usd else None,
            trace_id=span.traceId,
            span_id=span.spanId,
            raw_attributes=gen_ai.get("raw_attributes", {}),
            received_at=datetime.now(timezone.utc),
        )
        db.add(telemetry)
        result.records_created += 1
        logger.debug(
            f"[OpenRouter Broadcast] Stored uncorrelated telemetry: "
            f"generation_id={generation_id} model={model} cost=${cost_usd}"
        )


@router.get(
    "/webhooks/openrouter/health",
    tags=["provider-webhooks"],
)
async def openrouter_webhook_health(
    db: Session = Depends(get_db),
):
    """
    Health check endpoint for OpenRouter webhook configuration.

    Returns the configuration status without exposing sensitive data.
    """
    webhook_token = _get_openrouter_webhook_token(db)
    token_configured = bool(webhook_token)

    # Determine the source of the token
    token_source = None
    if token_configured:
        # Check if it came from credential service or env var
        try:
            credential_service = UnifiedCredentialService(
                db,
                ecosystem_id=ADMIN_ECOSYSTEM_ID,
                allow_admin_fallback=True
            )
            secret_key = credential_service._api_key('openrouter', 'webhook_token')
            db_token = credential_service.provider.get_secret(secret_key)
            token_source = "database" if db_token else "environment"
        except Exception:
            token_source = "environment"

    return {
        "status": "ready",
        "provider": "openrouter",
        "webhook_type": "broadcast",
        "authorization": "enabled" if token_configured else "disabled",
        "token_source": token_source,
        "warning": None if token_configured else "Webhook token not configured (set openrouter.webhook_token in api_keys.yaml or OPENROUTER_WEBHOOK_TOKEN env var)",
    }
