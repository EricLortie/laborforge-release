#!/usr/bin/env python3
"""
Test script for the analytics system
"""

import sys
import os

# Add project root to path
ROOT_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__)))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

from datetime import date, datetime
from modules.analytics_collector import AnalyticsCollector
from modules.database import SessionLocal
from modules.models import PlatformAnalytics, EcosystemAnalytics, AgentAnalytics

def test_analytics_collection():
    """Test the analytics collection system"""
    print("Testing analytics collection system...")
    
    try:
        # Create analytics collector
        collector = AnalyticsCollector()
        
        # Test platform analytics collection
        print("\n1. Testing platform analytics collection...")
        platform_analytics = collector.collect_platform_analytics()
        print(f"✅ Platform analytics collected: {len(platform_analytics)} metrics")
        print(f"   - Total conversations: {platform_analytics.get('total_conversations', 0)}")
        print(f"   - Total messages: {platform_analytics.get('total_messages', 0)}")
        print(f"   - Total agents: {platform_analytics.get('total_agents', 0)}")
        print(f"   - Total cost: ${platform_analytics.get('total_cost', 0):.2f}")
        
        # Test ecosystem analytics collection
        print("\n2. Testing ecosystem analytics collection...")
        db = SessionLocal()
        try:
            from modules.models import Ecosystem
            ecosystems = db.query(Ecosystem).all()
            
            for ecosystem in ecosystems:
                print(f"   Collecting analytics for ecosystem: {ecosystem.name} (ID: {ecosystem.id})")
                ecosystem_analytics = collector.collect_ecosystem_analytics(ecosystem.id)
                print(f"   ✅ Ecosystem {ecosystem.name}: {len(ecosystem_analytics)} metrics")
                print(f"      - Conversations: {ecosystem_analytics.get('total_conversations', 0)}")
                print(f"      - Messages: {ecosystem_analytics.get('total_messages', 0)}")
                print(f"      - Agents: {ecosystem_analytics.get('total_agents', 0)}")
                print(f"      - Cost: ${ecosystem_analytics.get('total_cost', 0):.2f}")
        finally:
            db.close()
        
        # Test agent analytics collection
        print("\n3. Testing agent analytics collection...")
        db = SessionLocal()
        try:
            from modules.models import Agent
            agents = db.query(Agent).limit(5).all()  # Test with first 5 agents
            
            for agent in agents:
                print(f"   Collecting analytics for agent: {agent.name} (ID: {agent.id})")
                agent_analytics = collector.collect_agent_analytics(agent.id)
                print(f"   ✅ Agent {agent.name}: {len(agent_analytics)} metrics")
                print(f"      - Conversations: {agent_analytics.get('conversation_count', 0)}")
                print(f"      - Messages: {agent_analytics.get('message_count', 0)}")
                print(f"      - Tokens: {agent_analytics.get('total_tokens', 0)}")
                print(f"      - Cost: ${agent_analytics.get('total_cost', 0):.2f}")
        finally:
            db.close()
        
        # Test all analytics collection
        print("\n4. Testing all analytics collection...")
        all_analytics = collector.collect_all_analytics()
        print(f"✅ All analytics collected:")
        print(f"   - Platform analytics: {'✅' if all_analytics.get('platform') else '❌'}")
        print(f"   - Ecosystem analytics: {len(all_analytics.get('ecosystems', []))} ecosystems")
        print(f"   - Agent analytics: {len(all_analytics.get('agents', []))} agents")
        
        print("\n🎉 Analytics collection test completed successfully!")
        return True
        
    except Exception as e:
        print(f"❌ Analytics collection test failed: {e}")
        import traceback
        traceback.print_exc()
        return False

def test_analytics_storage():
    """Test that analytics data is properly stored in the database"""
    print("\nTesting analytics data storage...")
    
    try:
        db = SessionLocal()
        
        # Check platform analytics
        platform_analytics = db.query(PlatformAnalytics).all()
        print(f"✅ Platform analytics records: {len(platform_analytics)}")
        
        # Check ecosystem analytics
        ecosystem_analytics = db.query(EcosystemAnalytics).all()
        print(f"✅ Ecosystem analytics records: {len(ecosystem_analytics)}")
        
        # Check agent analytics
        agent_analytics = db.query(AgentAnalytics).all()
        print(f"✅ Agent analytics records: {len(agent_analytics)}")
        
        # Show some sample data
        if platform_analytics:
            latest = platform_analytics[0]
            print(f"\nLatest platform analytics (date: {latest.date}):")
            print(f"   - Total conversations: {latest.total_conversations}")
            print(f"   - Total messages: {latest.total_messages}")
            print(f"   - Total cost: ${latest.total_cost:.2f}")
        
        db.close()
        print("\n🎉 Analytics storage test completed successfully!")
        return True
        
    except Exception as e:
        print(f"❌ Analytics storage test failed: {e}")
        import traceback
        traceback.print_exc()
        return False

def test_scheduled_tasks():
    """Test that scheduled tasks are properly configured"""
    print("\nTesting scheduled tasks configuration...")
    
    try:
        from modules.scheduler import TaskScheduler, TaskType
        
        scheduler = TaskScheduler()
        
        # Check if analytics tasks are configured
        analytics_tasks = [
            task for task in scheduler.get_all_tasks()
            if task.task_type in [
                TaskType.SYSTEM_ANALYTICS_COLLECTION,
                TaskType.ECOSYSTEM_ANALYTICS_COLLECTION,
                TaskType.AGENT_ANALYTICS_COLLECTION
            ]
        ]
        
        print(f"✅ Analytics scheduled tasks found: {len(analytics_tasks)}")
        
        for task in analytics_tasks:
            print(f"   - {task.name} ({task.task_id})")
            print(f"     Type: {task.task_type.value}")
            print(f"     Schedule: {task.schedule}")
            print(f"     Status: {task.status.value}")
            print(f"     Paused: {task.is_paused}")
        
        print("\n🎉 Scheduled tasks test completed successfully!")
        return True
        
    except Exception as e:
        print(f"❌ Scheduled tasks test failed: {e}")
        import traceback
        traceback.print_exc()
        return False

def main():
    """Run all analytics tests"""
    print("🧪 Testing LaborForge Analytics System")
    print("=" * 50)
    
    tests = [
        ("Analytics Collection", test_analytics_collection),
        ("Analytics Storage", test_analytics_storage),
        ("Scheduled Tasks", test_scheduled_tasks)
    ]
    
    results = []
    for test_name, test_func in tests:
        print(f"\n{'='*20} {test_name} {'='*20}")
        try:
            result = test_func()
            results.append((test_name, result))
        except Exception as e:
            print(f"❌ {test_name} test failed with exception: {e}")
            results.append((test_name, False))
    
    # Summary
    print(f"\n{'='*50}")
    print("📊 TEST RESULTS SUMMARY")
    print("=" * 50)
    
    passed = 0
    total = len(results)
    
    for test_name, result in results:
        status = "✅ PASS" if result else "❌ FAIL"
        print(f"{status} {test_name}")
        if result:
            passed += 1
    
    print(f"\nOverall: {passed}/{total} tests passed")
    
    if passed == total:
        print("🎉 All tests passed! Analytics system is working correctly.")
    else:
        print("⚠️  Some tests failed. Please check the errors above.")
    
    return passed == total

if __name__ == "__main__":
    success = main()
    sys.exit(0 if success else 1) 