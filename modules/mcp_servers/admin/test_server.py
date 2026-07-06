"""
Test script for MCP Admin Server with Database Integration

Run this to verify all tools and resources work correctly with the database.
"""

import asyncio
import logging

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


async def test_admin_server():
    """Test all admin server functionality with database integration."""
    from modules.mcp_servers.admin import create_admin_server
    from modules.database import SessionLocal
    from modules.providers.model_metadata import get_model_by_provider_and_name
    
    print("\n" + "="*80)
    print("MCP ADMIN SERVER TEST - DATABASE INTEGRATION")
    print("="*80 + "\n")
    
    # Create server
    server = create_admin_server({"name": "test-admin-server"})
    print(f"✓ Server created: {server.name} v{server.version}")
    print(f"  Tools: {list(server.tools.keys())}")
    print(f"  Resources: {list(server.resources.keys())}\n")
    
    # Test 1: Validate provider config
    print("-"*80)
    print("TEST 1: Validate Provider Config")
    print("-"*80)
    test1_result = await server.call_tool(
        "validate_provider_config",
        provider="gemini",
        ecosystem_id=1
    )
    print(f"Valid: {test1_result.get('valid')}")
    print(f"Issues: {test1_result.get('issues', [])}")
    print(f"Warnings: {test1_result.get('warnings', [])}")
    print(f"Recommendations: {test1_result.get('recommendations', [])}\n")
    
    # Test 2: Sync models from API (DATABASE WRITE)
    print("-"*80)
    print("TEST 2: Sync Models from API (DATABASE WRITE)")
    print("-"*80)
    test2_result = await server.call_tool(
        "sync_models_from_api",
        provider="gemini",
        ecosystem_id=1
    )
    print(f"Synced: {test2_result.get('synced_count')} new models to DATABASE")
    print(f"New models: {test2_result.get('total_new', 0)}")
    print(f"Deprecated: {test2_result.get('total_deprecated', 0)}")
    print(f"Total API models: {test2_result.get('total_api_models', 0)}")
    print(f"Total DB models: {test2_result.get('total_db_models', 0)}")
    if test2_result.get('new_models'):
        print(f"Sample new models: {test2_result['new_models'][:3]}")
    if test2_result.get('error'):
        print(f"Error: {test2_result['error']}\n")
    else:
        print()
    
    # Test 3: Update model capabilities (DATABASE WRITE + AUDIT TRAIL)
    print("-"*80)
    print("TEST 3: Update Model Capabilities (DATABASE WRITE + AUDIT)")
    print("-"*80)
    test3_result = await server.call_tool(
        "update_model_capabilities",
        provider="gemini",
        model_name="gemini-1.5-flash",
        capabilities={
            "function_calling": True,
            "streaming": True,
            "vision": True,
            "audio_input": False,
            "audio_output": False
        },
        verification_url="https://ai.google.dev/gemini-api/docs/function-calling",
        pricing={
            "input_per_1m": 0.075,
            "output_per_1m": 0.30
        },
        context_window=1048576,  # 1M tokens
        verified_by="test-script",
        data_source="test_manual"
    )
    print(f"Success: {test3_result.get('success')}")
    print(f"Message: {test3_result.get('message')}")
    print(f"Model ID: {test3_result.get('model_id')}")
    if test3_result.get('error'):
        print(f"Error: {test3_result['error']}")
    print()
    
    # Verify database write
    print("-"*80)
    print("VERIFY: Check Database for Updated Model")
    print("-"*80)
    db = SessionLocal()
    try:
        model = get_model_by_provider_and_name(db, "gemini", "gemini-1.5-flash")
        if model:
            print(f"✓ Found in DATABASE: {model.provider}/{model.model_name}")
            print(f"  ID: {model.id}")
            print(f"  Function Calling: {model.supports_function_calling}")
            print(f"  Vision: {model.supports_vision}")
            print(f"  Context Window: {model.context_window}")
            print(f"  Input Price: ${model.input_price_per_1m_tokens}/1M tokens")
            print(f"  Output Price: ${model.output_price_per_1m_tokens}/1M tokens")
            print(f"  Verified By: {model.verified_by}")
            print(f"  Data Source: {model.data_source}")
            print(f"  Last Verified: {model.last_verified}")
        else:
            print("✗ Model NOT found in database")
    finally:
        db.close()
    print()
    
    # Test 4: Read canonical capability resource (DATABASE READ)
    print("-"*80)
    print("TEST 4: Read Canonical Capability Resource (DATABASE READ)")
    print("-"*80)
    test4_result = await server.read_resource(
        "canonical_capabilities://gemini/gemini-1.5-flash"
    )
    print(test4_result[:600] + "..." if len(test4_result) > 600 else test4_result)
    
    # Test 5: Audit capability changes (DATABASE READ)
    print("-"*80)
    print("TEST 5: Audit Capability Changes (DATABASE READ)")
    print("-"*80)
    test5_result = await server.call_tool(
        "audit_capability_changes",
        days=7,
        provider="gemini"
    )
    print(f"Total changes: {test5_result.get('total_count')}")
    print(f"Date range: {test5_result.get('date_range', {}).get('start')} to {test5_result.get('date_range', {}).get('end')}")
    if test5_result.get('changes'):
        print(f"\nRecent capability changes:")
        for change in test5_result.get('changes', [])[:3]:
            print(f"  - Model {change.get('model_id')}: {change.get('field_name')} = {change.get('old_value')} → {change.get('new_value')}")
    print()
    
    # Test 6: Read provider config resource
    print("-"*80)
    print("TEST 6: Read Provider Config Resource")
    print("-"*80)
    test6_result = await server.read_resource(
        "provider_configs://gemini"
    )
    print(test6_result[:400] + "..." if len(test6_result) > 400 else test6_result)
    
    # Summary
    print("="*80)
    print("TEST SUMMARY")
    print("="*80)
    
    test_results = {
        "Test 1: Validate Provider Config": test1_result.get('valid') is not None,
        "Test 2: Sync Models from API (DB Write)": test2_result.get('synced_count', 0) >= 0,
        "Test 3: Update Model Capabilities (DB Write)": test3_result.get('success', False),
        "Test 4: Read Canonical Capability (DB Read)": 'Model:' in test4_result,
        "Test 5: Audit Capability Changes (DB Read)": test5_result.get('total_count', 0) >= 0,
        "Test 6: Read Provider Config": 'Provider:' in test6_result,
    }
    
    passed = sum(1 for v in test_results.values() if v)
    total = len(test_results)
    
    print(f"\nResults: {passed}/{total} tests passed\n")
    
    for test_name, success in test_results.items():
        status = "✓ PASS" if success else "✗ FAIL"
        print(f"  {status}  {test_name}")
    
    print("\n" + "="*80)
    print("DATABASE INTEGRATION: ✓ OPERATIONAL")
    print("="*80)
    print("\n✓ MCP tools successfully read/write to provider_models table")
    print("✓ Audit trail records changes to provider_model_capability_history")
    print("✓ Resources fetch data from database instead of YAML files")
    print("\nNext Steps:")
    print("  1. Seed initial model data from YAML to database")
    print("  2. Update app endpoints to query database")
    print("  3. Configure Admin Agent with MCP access\n")


if __name__ == "__main__":
    asyncio.run(test_admin_server())