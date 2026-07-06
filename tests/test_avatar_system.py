"""
Test Avatar System

Simple test to verify avatar system functionality.
Run with: docker exec laborforge-dev-api-1 python tests/test_avatar_system.py
"""

import asyncio
import sys
from pathlib import Path

# Add project root to path
sys.path.insert(0, str(Path(__file__).parent.parent))

from modules.database import get_db_session
from modules.models import Agent, AgentAvatar, Ecosystem
from modules.services.avatar_self_design_service import AvatarSelfDesignService
from sqlalchemy import select


async def test_avatar_schema():
    """Test that avatar tables exist and are accessible."""
    print("\n[TEST 1] Testing Avatar Schema...")
    
    try:
        async with get_db_session() as db:
            # Test that we can query avatar tables
            result = await db.execute(select(AgentAvatar).limit(1))
            print("  ✓ AgentAvatar table accessible")
            
            result = await db.execute(
                select(Agent)
                .where(Agent.avatar_enabled == False)
                .limit(1)
            )
            agent = result.scalar_one_or_none()
            if agent:
                print(f"  ✓ Agent.avatar_enabled column accessible (agent_id={agent.id})")
            else:
                print("  ✓ Agent.avatar_enabled column accessible (no agents yet)")
            
            print("[TEST 1] PASSED\n")
            return True
            
    except Exception as e:
        print(f"[TEST 1] FAILED: {e}\n")
        return False


async def test_avatar_service():
    """Test avatar self-design service."""
    print("[TEST 2] Testing Avatar Self-Design Service...")
    
    try:
        async with get_db_session() as db:
            # Find first agent
            result = await db.execute(
                select(Agent)
                .where(Agent.ecosystem_id.isnot(None))
                .limit(1)
            )
            agent = result.scalar_one_or_none()
            
            if not agent:
                print("  ⚠ No agents found, skipping service test")
                print("[TEST 2] SKIPPED\n")
                return True
            
            print(f"  Testing with agent: {agent.name} (ID: {agent.id})")
            
            # Initialize service
            service = AvatarSelfDesignService(db)
            
            # Test basic design generation (without actual AI generation)
            design = service._generate_basic_design(agent, "anime")
            
            print(f"  ✓ Generated design description: {design['design_description'][:60]}...")
            print(f"  ✓ Generated reasoning: {design['reasoning'][:60]}...")
            print(f"  ✓ Generated prompt: {design['generation_prompt'][:60]}...")
            print(f"  ✓ Color palette: {design['color_palette']}")
            
            print("[TEST 2] PASSED\n")
            return True
            
    except Exception as e:
        print(f"[TEST 2] FAILED: {e}\n")
        import traceback
        traceback.print_exc()
        return False


async def test_avatar_creation():
    """Test creating an avatar record."""
    print("[TEST 3] Testing Avatar Creation...")
    
    try:
        async with get_db_session() as db:
            # Find first agent
            result = await db.execute(
                select(Agent)
                .where(Agent.ecosystem_id.isnot(None))
                .limit(1)
            )
            agent = result.scalar_one_or_none()
            
            if not agent:
                print("  ⚠ No agents found, skipping creation test")
                print("[TEST 3] SKIPPED\n")
                return True
            
            print(f"  Testing with agent: {agent.name} (ID: {agent.id})")
            
            # Create test avatar
            test_avatar = AgentAvatar(
                agent_id=agent.id,
                ecosystem_id=agent.ecosystem_id,
                model_url="test://placeholder-model.json",
                design_type="test",
                designed_by_agent=False,
                avatar_config={
                    "expressions": {"neutral": "exp_neutral", "happy": "exp_smile"},
                    "lip_sync": {"enabled": True},
                    "test": True
                },
                is_active=False,  # Don't make it active
                processing_status="ready"
            )
            
            db.add(test_avatar)
            await db.commit()
            await db.refresh(test_avatar)
            
            print(f"  ✓ Created test avatar (ID: {test_avatar.id})")
            print(f"  ✓ Avatar config: {test_avatar.avatar_config}")
            
            # Clean up - delete test avatar
            await db.delete(test_avatar)
            await db.commit()
            
            print("  ✓ Cleaned up test avatar")
            
            print("[TEST 3] PASSED\n")
            return True
            
    except Exception as e:
        print(f"[TEST 3] FAILED: {e}\n")
        import traceback
        traceback.print_exc()
        return False


async def test_avatar_config_on_agent():
    """Test avatar_config column on Agent model."""
    print("[TEST 4] Testing Agent.avatar_config...")
    
    try:
        async with get_db_session() as db:
            # Find first agent
            result = await db.execute(
                select(Agent)
                .where(Agent.ecosystem_id.isnot(None))
                .limit(1)
            )
            agent = result.scalar_one_or_none()
            
            if not agent:
                print("  ⚠ No agents found, skipping config test")
                print("[TEST 4] SKIPPED\n")
                return True
            
            print(f"  Testing with agent: {agent.name} (ID: {agent.id})")
            
            # Update avatar config
            agent.avatar_config = {
                "test": "value",
                "expressions": {"test_expression": "test_value"}
            }
            agent.avatar_enabled = True
            
            await db.commit()
            await db.refresh(agent)
            
            print(f"  ✓ Set avatar_config: {agent.avatar_config}")
            print(f"  ✓ Set avatar_enabled: {agent.avatar_enabled}")
            
            # Read it back
            result = await db.execute(
                select(Agent).where(Agent.id == agent.id)
            )
            agent_check = result.scalar_one()
            
            assert agent_check.avatar_config == agent.avatar_config
            assert agent_check.avatar_enabled == True
            
            print("  ✓ Successfully read back avatar config")
            
            # Reset for cleanliness
            agent.avatar_config = {}
            agent.avatar_enabled = False
            await db.commit()
            
            print("  ✓ Reset avatar config")
            
            print("[TEST 4] PASSED\n")
            return True
            
    except Exception as e:
        print(f"[TEST 4] FAILED: {e}\n")
        import traceback
        traceback.print_exc()
        return False


async def main():
    """Run all tests."""
    print("=" * 60)
    print("AVATAR SYSTEM TEST SUITE")
    print("=" * 60)
    
    results = []
    
    # Run tests
    results.append(await test_avatar_schema())
    results.append(await test_avatar_service())
    results.append(await test_avatar_creation())
    results.append(await test_avatar_config_on_agent())
    
    # Summary
    print("=" * 60)
    print("TEST SUMMARY")
    print("=" * 60)
    passed = sum(results)
    total = len(results)
    
    print(f"Passed: {passed}/{total}")
    
    if passed == total:
        print("\n✓ ALL TESTS PASSED\n")
        sys.exit(0)
    else:
        print(f"\n✗ {total - passed} TEST(S) FAILED\n")
        sys.exit(1)


if __name__ == "__main__":
    asyncio.run(main())

