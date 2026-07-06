# Video Cost Tracking Integration

**Date**: 2025-10-12  
**Status**: Design Document  
**Integration**: Extends existing `CostTracker` infrastructure

---

## Overview

Video cost tracking integrates with the existing LiteLLM/LLM cost tracking system in `modules/cost_tracker.py` and `modules/pricing_manager.py`. This design extends the current infrastructure rather than creating a separate system.

---

## Existing Cost Tracking Infrastructure

### **Current Components**

```
modules/cost_tracker.py       - Main CostTracker class (LLM usage tracking)
modules/pricing_manager.py    - PricingManager (pricing data management)
modules/pricing_scraper.py    - PricingScraper (fetch pricing from websites)
modules/models.py             - ProviderModel table (stores pricing + metadata)
modules/models.py             - ConversationAnalytics (aggregated costs)
```

### **Current Data Flow**

```
Message created
  ↓
CostTracker.calculate_message_cost()
  ↓
PricingManager.get_pricing_for_model()
  ↓
Cost = (input_tokens × input_price) + (output_tokens × output_price)
  ↓
Aggregated to: ConversationAnalytics, platform-wide, ecosystem-level
```

### **Current Aggregation**

- **Message-level**: `CostTracker.calculate_message_cost(message)`
- **Conversation-level**: `CostTracker.calculate_conversation_cost(conversation_id)`
- **Platform-level**: `CostTracker.calculate_platform_cost(time_range)`
- **Ecosystem-level**: `CostTracker.calculate_ecosystem_cost(ecosystem_id, time_range)`

---

## Video Cost Tracking Design

### **1. Database Schema Extension**

Add new table for video generation costs:

```python
# modules/models.py - ADD

class VideoGenerationCost(Base):
    """
    Track video generation costs.
    Integrates with existing CostTracker infrastructure.
    """
    __tablename__ = "video_generation_costs"
    __table_args__ = {"extend_existing": True}
    
    # Primary key
    id = Column(BigInteger, primary_key=True, autoincrement=True)
    
    # Context
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id"), nullable=False, index=True)
    agent_id = Column(Integer, ForeignKey("agents.id"), nullable=True, index=True)
    conversation_id = Column(Integer, ForeignKey("conversations.id"), nullable=True, index=True)
    
    # Provider info
    provider = Column(String(100), nullable=False, index=True)  # "mcp_heygen", "google_video"
    provider_type = Column(String(20), nullable=False)  # "mcp" or "traditional"
    mcp_server_instance_id = Column(Integer, ForeignKey("mcp_server_instances.id"), nullable=True)
    
    # Video details
    video_id = Column(String(500), nullable=False, index=True)
    video_url = Column(Text, nullable=True)
    duration_seconds = Column(Integer, nullable=True)
    resolution = Column(String(20), nullable=True)
    
    # Cost calculation
    cost = Column(Float, nullable=False, default=0.0)  # Actual cost in USD
    cost_per_second = Column(Float, nullable=True)  # Unit pricing used
    pricing_tier = Column(String(50), nullable=True)  # "standard", "premium", etc.
    estimated_cost = Column(Boolean, default=True)  # True if estimated, False if actual from API
    
    # Credits (for HeyGen MCP)
    credits_used = Column(Float, nullable=True)  # HeyGen credits consumed
    credits_before = Column(Float, nullable=True)  # Credit balance before
    credits_after = Column(Float, nullable=True)  # Credit balance after
    
    # Metadata
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False, index=True)
    
    # Relationships
    ecosystem = relationship("Ecosystem", back_populates="video_costs")
    agent = relationship("Agent")
    conversation = relationship("Conversation")
    mcp_server_instance = relationship("MCPServerInstance")
```

### **2. Extend CostTracker Class**

Add video cost methods to existing `CostTracker`:

```python
# modules/cost_tracker.py - EXTEND existing class

class CostTracker:
    # ... existing LLM methods ...
    
    def calculate_video_cost(
        self,
        provider: str,
        duration_seconds: int,
        resolution: Optional[str] = None
    ) -> float:
        """
        Calculate estimated cost for video generation.
        
        Args:
            provider: Provider ID (e.g., "mcp_heygen", "google_video")
            duration_seconds: Video duration in seconds
            resolution: Video resolution (e.g., "1080p", "720p")
            
        Returns:
            Estimated cost in USD
        """
        # Get pricing from MCP metadata or provider config
        pricing = self._get_video_pricing(provider)
        
        if not pricing:
            logger.warning(f"No pricing data for video provider: {provider}")
            return 0.0
        
        # Calculate based on pricing structure
        if 'cost_per_second' in pricing:
            cost = duration_seconds * pricing['cost_per_second']
        elif 'cost_per_video' in pricing:
            cost = pricing['cost_per_video']
        else:
            cost = 0.0
        
        # Apply resolution multiplier if available
        if resolution and 'resolution_multipliers' in pricing:
            multiplier = pricing['resolution_multipliers'].get(resolution, 1.0)
            cost *= multiplier
        
        return cost
    
    def _get_video_pricing(self, provider: str) -> Optional[Dict]:
        """
        Get video pricing from MCP metadata or database.
        
        Priority:
        1. MCP server capability_metadata (for MCP providers)
        2. Database ProviderModel table (for traditional providers)
        3. Fallback to estimated pricing
        """
        if provider.startswith('mcp_'):
            return self._get_mcp_video_pricing(provider)
        else:
            return self._get_traditional_video_pricing(provider)
    
    def _get_mcp_video_pricing(self, provider: str) -> Optional[Dict]:
        """Extract pricing from MCP server capability_metadata."""
        db = SessionLocal()
        try:
            # Parse provider: "mcp_123" → instance_id = 123
            instance_id = int(provider.split('_')[1])
            
            # Get MCP server instance
            instance = db.query(MCPServerInstance).filter_by(id=instance_id).first()
            if not instance or not instance.definition:
                return None
            
            # Extract cost_tracking from capability_metadata
            capability_metadata = instance.definition.capability_metadata or {}
            cost_tracking = capability_metadata.get('cost_tracking', {})
            
            if not cost_tracking.get('enabled'):
                return None
            
            # Get pricing tiers
            pricing_tiers = cost_tracking.get('pricing_tiers', [])
            if pricing_tiers:
                # Use first tier (typically "standard")
                standard_tier = pricing_tiers[0]
                return {
                    'cost_per_second': standard_tier.get('cost_per_second', 0),
                    'tier_name': standard_tier.get('name', 'standard')
                }
            
            # Fallback to estimated_cost_per_unit
            return {
                'cost_per_video': cost_tracking.get('estimated_cost_per_unit', 0)
            }
            
        except Exception as e:
            logger.error(f"Error getting MCP video pricing: {e}")
            return None
        finally:
            db.close()
    
    def _get_traditional_video_pricing(self, provider: str) -> Optional[Dict]:
        """Get pricing for traditional video providers from database."""
        db = SessionLocal()
        try:
            # Query ProviderModel for video pricing
            provider_model = db.query(ProviderModel).filter_by(
                provider=provider,
                capability_type='video_generation'
            ).first()
            
            if not provider_model or not provider_model.pricing_data:
                return None
            
            return provider_model.pricing_data
            
        except Exception as e:
            logger.error(f"Error getting traditional video pricing: {e}")
            return None
        finally:
            db.close()
    
    def log_video_cost(
        self,
        ecosystem_id: int,
        video_result: 'VideoResult',
        agent_id: Optional[int] = None,
        conversation_id: Optional[int] = None,
        actual_cost: Optional[float] = None,
        credits_used: Optional[float] = None
    ):
        """
        Log video generation cost to database.
        
        Args:
            ecosystem_id: Ecosystem ID
            video_result: VideoResult from VideoGenerationExecutor
            agent_id: Optional agent ID
            conversation_id: Optional conversation ID
            actual_cost: Actual cost if known (from provider API)
            credits_used: Credits used (for HeyGen MCP)
        """
        db = SessionLocal()
        try:
            # Calculate estimated cost if not provided
            if actual_cost is None:
                actual_cost = self.calculate_video_cost(
                    provider=video_result.provider,
                    duration_seconds=video_result.duration_seconds or 0,
                    resolution=video_result.resolution
                )
            
            # Create cost record
            cost_record = VideoGenerationCost(
                ecosystem_id=ecosystem_id,
                agent_id=agent_id,
                conversation_id=conversation_id,
                provider=video_result.provider,
                provider_type=video_result.provider_type,
                video_id=video_result.video_id,
                video_url=video_result.video_url,
                duration_seconds=video_result.duration_seconds,
                resolution=video_result.resolution,
                cost=actual_cost,
                estimated_cost=(actual_cost is None),
                credits_used=credits_used
            )
            
            db.add(cost_record)
            db.commit()
            
            logger.info(
                f"Logged video cost: ${actual_cost:.4f} for video {video_result.video_id} "
                f"(provider: {video_result.provider}, duration: {video_result.duration_seconds}s)"
            )
            
        except Exception as e:
            logger.error(f"Error logging video cost: {e}")
            db.rollback()
        finally:
            db.close()
    
    def calculate_platform_cost(self, time_range: str = "30d") -> Dict:
        """
        Calculate platform-wide costs INCLUDING VIDEO.
        Extends existing method to include video costs.
        """
        # ... existing LLM cost calculation ...
        result = super().calculate_platform_cost(time_range)
        
        # ADD: Video cost aggregation
        db = SessionLocal()
        try:
            # Calculate video costs
            video_cost_query = db.query(
                func.sum(VideoGenerationCost.cost)
            ).filter(
                VideoGenerationCost.created_at >= start_date,
                VideoGenerationCost.created_at <= end_date
            )
            
            total_video_cost = video_cost_query.scalar() or 0.0
            
            # Video costs by provider
            video_costs_by_provider = db.query(
                VideoGenerationCost.provider,
                func.sum(VideoGenerationCost.cost),
                func.count(VideoGenerationCost.id)
            ).filter(
                VideoGenerationCost.created_at >= start_date,
                VideoGenerationCost.created_at <= end_date
            ).group_by(VideoGenerationCost.provider).all()
            
            video_costs_dict = {
                provider: {"cost": float(cost), "count": count}
                for provider, cost, count in video_costs_by_provider
            }
            
            # Add to result
            result['video_costs'] = {
                'total': total_video_cost,
                'by_provider': video_costs_dict
            }
            result['total_cost'] += total_video_cost
            
        except Exception as e:
            logger.error(f"Error calculating video costs: {e}")
            result['video_costs'] = {'total': 0.0, 'by_provider': {}}
        finally:
            db.close()
        
        return result
```

### **3. Integrate with VideoGenerationExecutor**

Add cost logging after video generation:

```python
# modules/agents/video_executor.py - ADD cost logging

async def generate_video(self, ecosystem_id: int, text: str, **kwargs) -> VideoResult:
    """Generate video and log cost."""
    
    # ... existing video generation logic ...
    result = await self._generate_via_mcp(...)  # or _generate_via_traditional
    
    # LOG COST
    if result.status == "complete":
        await self._log_video_cost(result, ecosystem_id, agent_id, conversation_id)
    
    return result

async def _log_video_cost(
    self,
    result: VideoResult,
    ecosystem_id: int,
    agent_id: Optional[int],
    conversation_id: Optional[int]
):
    """Log video generation cost using HeyGen MCP check_credits if available."""
    
    actual_cost = None
    credits_used = None
    
    # For MCP providers, try to get actual cost from check_credits
    if result.provider_type == "mcp" and result.metadata.get("mcp_server_id"):
        try:
            # Query HeyGen MCP check_credits tool
            credits_result = await self.mcp_manager.call_tool(
                server_id=result.metadata["mcp_server_id"],
                tool_name="check_credits",
                arguments={}
            )
            
            # Parse credit info
            credits_info = self._parse_credit_info(credits_result)
            credits_used = credits_info.get("credits_used")
            
            # Convert credits to USD (HeyGen: 1 credit = $0.01 or similar)
            if credits_used:
                actual_cost = credits_used * HEYGEN_CREDIT_VALUE
                
        except Exception as e:
            logger.warning(f"Could not fetch actual cost from MCP: {e}")
    
    # Log to database via CostTracker
    from modules.cost_tracker import cost_tracker
    cost_tracker.log_video_cost(
        ecosystem_id=ecosystem_id,
        video_result=result,
        agent_id=agent_id,
        conversation_id=conversation_id,
        actual_cost=actual_cost,
        credits_used=credits_used
    )
```

---

## HeyGen MCP Integration

### **Using `check_credits` Tool**

HeyGen MCP provides a `check_credits` tool to query actual credit usage:

```python
# Query HeyGen credit balance
result = await mcp_manager.call_tool(
    server_id=heygen_mcp_server_id,
    tool_name="check_credits",
    arguments={}
)

# Example response:
{
    "success": True,
    "content": [
        {
            "type": "text",
            "text": '{"credits": 150.5, "credits_used_today": 12.3}'
        }
    ]
}
```

### **Cost Tracking Flow**

```
1. Before video generation:
   - Query check_credits → credits_before = 150.5

2. Generate video:
   - Call create_video tool

3. After video completion:
   - Query check_credits → credits_after = 148.2
   - Calculate: credits_used = 150.5 - 148.2 = 2.3 credits

4. Convert to USD:
   - actual_cost = 2.3 × $0.01 = $0.023

5. Log to VideoGenerationCost table:
   - cost = $0.023
   - estimated_cost = False (actual from API)
   - credits_used = 2.3
```

---

## Frontend Integration

### **Cost Dashboard**

Add video costs to existing analytics dashboard:

```typescript
// frontend/src/components/analytics/CostDashboard.tsx

interface PlatformCosts {
  total_cost: number;
  llm_costs: { ... };
  video_costs: {
    total: number;
    by_provider: {
      [provider: string]: { cost: number; count: number };
    };
  };
}

function CostDashboard() {
  const { data: costs } = useQuery({
    queryKey: ['platform-costs', timeRange],
    queryFn: () => api.get('/api/analytics/costs', { params: { time_range: timeRange } })
  });
  
  return (
    <>
      <Card>
        <Typography>Total Platform Cost: ${costs.total_cost}</Typography>
        <Typography>LLM Costs: ${costs.llm_costs.total}</Typography>
        <Typography>Video Costs: ${costs.video_costs.total}</Typography>
      </Card>
      
      <Card>
        <Typography>Video Generation Breakdown</Typography>
        {Object.entries(costs.video_costs.by_provider).map(([provider, data]) => (
          <Box key={provider}>
            <Typography>{provider}: ${data.cost} ({data.count} videos)</Typography>
          </Box>
        ))}
      </Card>
    </>
  );
}
```

---

## API Endpoints

### **Get Costs**

```python
# modules/api/analytics.py - EXTEND existing endpoint

@router.get("/costs")
async def get_platform_costs(
    time_range: str = "30d",
    ecosystem_id: Optional[int] = None,
    db: Session = Depends(get_db_session)
):
    """Get platform or ecosystem costs (LLM + VIDEO)."""
    
    from modules.cost_tracker import cost_tracker
    
    if ecosystem_id:
        costs = cost_tracker.calculate_ecosystem_cost(ecosystem_id, time_range)
    else:
        costs = cost_tracker.calculate_platform_cost(time_range)
    
    return costs
```

---

## Migration Path

### **Phase 1: Database Schema**
- Add `VideoGenerationCost` table via Alembic migration
- Add relationship to `Ecosystem` model

### **Phase 2: CostTracker Extension**
- Implement `calculate_video_cost()` method
- Implement `log_video_cost()` method
- Extend `calculate_platform_cost()` to include video costs

### **Phase 3: Executor Integration**
- Add `_log_video_cost()` to VideoGenerationExecutor
- Implement HeyGen MCP `check_credits` integration

### **Phase 4: Frontend**
- Extend analytics dashboard to show video costs
- Add video cost breakdown by provider

---

## Testing

### **Unit Tests**

```python
def test_calculate_video_cost_heygen():
    cost = cost_tracker.calculate_video_cost(
        provider="mcp_heygen",
        duration_seconds=120,
        resolution="1080p"
    )
    assert cost == 120 * 0.02  # $0.02/second standard tier

def test_log_video_cost():
    result = VideoResult(
        video_id="test123",
        status="complete",
        duration_seconds=60,
        provider="mcp_heygen",
        provider_type="mcp"
    )
    
    cost_tracker.log_video_cost(
        ecosystem_id=1,
        video_result=result,
        actual_cost=1.20
    )
    
    # Verify database record created
    db = SessionLocal()
    record = db.query(VideoGenerationCost).filter_by(video_id="test123").first()
    assert record.cost == 1.20
```

---

## Summary

**Integration Points**:
1. ✅ **Database**: Add `VideoGenerationCost` table
2. ✅ **CostTracker**: Extend with video cost methods
3. ✅ **VideoGenerationExecutor**: Log costs after generation
4. ✅ **HeyGen MCP**: Use `check_credits` for actual costs
5. ✅ **Analytics**: Include video in platform-wide cost aggregation
6. ✅ **Frontend**: Display video costs in dashboard

**Key Principle**: Extend existing system, don't create parallel infrastructure.



