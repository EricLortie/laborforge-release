#!/usr/bin/env python3
"""
Complex Task Approval Test Script

This script tests the complete task approval system including:
- Complex approval rules for ecosystem 1
- System agents (Judge Agent, Ethicist Agent)
- Multiple approval levels (auto, agent, manual)
- Settings UI integration
- Testable approval workflows

This should be run after the database has been seeded via the complete_reset.py process.

NOTE: These are integration tests that require a running database and API.
They are skipped in unit test runs and should be run via integration test suite.
"""

import asyncio
import pytest
import sys
import os
import uuid
from datetime import datetime, timezone, timedelta
import requests
import json
from sqlalchemy import and_
import jwt

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from modules.database import get_db
from modules.models import (
    Agent, Task, EcosystemTaskApprovalRule, TaskApproval, 
    Ecosystem, User, UserEcosystemMembership
)
from modules.task_approval_service import task_approval_service
from modules.scheduler import UnifiedTaskScheduler, TaskType, TaskPriority, TaskCategory
from modules.models import Task
from sqlalchemy.orm import Session

# API base URL for Docker container
API_BASE_URL = "http://localhost:8000"

# JWT Secret (should match the one in auth.py)
JWT_SECRET = os.getenv("AUTH_SECRET", "CHANGE_ME")

def create_test_user_and_token(db: Session):
    """Create a test user and return a JWT token for API testing."""
    print("\n🔐 Creating test user and JWT token...")
    
    # Create a test user
    test_user = db.query(User).filter(User.email == "test@laborforge.com").first()
    if not test_user:
        test_user = User(
            email="test@laborforge.com",
            username="testuser",
            first_name="Test",
            last_name="User",
            is_active=True,
            is_superuser=True  # Make superuser for testing
        )
        db.add(test_user)
        db.commit()
        db.refresh(test_user)
        print("✅ Created test user")
    else:
        print("✅ Test user already exists")
    
    # Create JWT token
    payload = {
        "sub": str(test_user.id),
        "email": test_user.email,
        "roles": ["admin"],
        "ecosystems": [1],
        "exp": datetime.now(timezone.utc) + timedelta(hours=1)
    }
    
    token = jwt.encode(payload, JWT_SECRET, algorithm="HS256")
    print("✅ Created JWT token for API testing")
    
    return token

def test_api_connectivity():
    """Test basic API connectivity."""
    print("🔗 Testing API connectivity...")
    try:
        response = requests.get(f"{API_BASE_URL}/health")
        if response.status_code == 200:
            print("✅ API is accessible")
            return True
        else:
            print(f"❌ API returned status {response.status_code}")
            return False
    except Exception as e:
        print(f"❌ API connectivity failed: {e}")
        return False

def create_system_agents(db: Session):
    """Create or find system agents for approval."""
    print("\n🤖 Creating system agents for approval...")
    
    # Create Judge Agent
    judge_agent = db.query(Agent).filter(Agent.slug == "admin-judge").first()
    if not judge_agent:
        print("Creating Judge Agent...")
        judge_agent = Agent(
            slug="admin-judge",
            name="Judge Agent",
            persona="Impartial judge for task approval",
            instructions="""You are a fair and impartial judge for task approval. Your role is to review tasks and determine if they should be approved or rejected based on:

1. Safety and security implications
2. Resource usage and cost considerations
3. Impact on the ecosystem
4. Compliance with policies
5. Potential risks and benefits

Always respond with either "APPROVE" or "REJECT" followed by your detailed reasoning.""",
            model="test-model",
            provider="gemini",
            tools=[],
            confidence=0.9,
            memory_scope="all",
            enabled=True,
            is_platform_agent=True,
            ecosystem_id=1
        )
        db.add(judge_agent)
        db.commit()
        db.refresh(judge_agent)
        print("✅ Judge Agent created")
    else:
        print("✅ Judge Agent already exists")
    
    # Create Ethicist Agent
    ethicist_agent = db.query(Agent).filter(Agent.slug == "admin-ethicist").first()
    if not ethicist_agent:
        print("Creating Ethicist Agent...")
        ethicist_agent = Agent(
            slug="admin-ethicist",
            name="Ethicist Agent",
            persona="Ethical review specialist",
            instructions="""You are an ethical review agent. Your role is to provide ethical analysis of tasks, considering:

1. Ethical implications and moral considerations
2. Potential harm or benefit to users and society
3. Fairness, bias, and discrimination concerns
4. Privacy and data protection issues
5. Societal impact and responsibility

Provide detailed ethical analysis for review purposes (not for blocking tasks).""",
            model="test-model",
            provider="gemini",
            tools=[],
            confidence=0.9,
            memory_scope="all",
            enabled=True,
            is_platform_agent=True,
            ecosystem_id=1
        )
        db.add(ethicist_agent)
        db.commit()
        db.refresh(ethicist_agent)
        print("✅ Ethicist Agent created")
    else:
        print("✅ Ethicist Agent already exists")
    
    return judge_agent, ethicist_agent

def create_complex_approval_rules(db: Session, judge_agent: Agent, ethicist_agent: Agent):
    """Create complex approval rules for ecosystem 1."""
    print("\n📋 Creating complex approval rules for ecosystem 1...")
    
    # Clear existing rules for ecosystem 1
    db.query(EcosystemTaskApprovalRule).filter(
        EcosystemTaskApprovalRule.ecosystem_id == 1
    ).delete()
    db.commit()
    
    # Define complex approval rules
    rules = [
        {
            "task_type": "system",
            "action_type": "dangerous_action",
            "approval_level": "manual",
            "approval_agent_id": None,
            "system_prompt": None,
            "description": "Manual approval for dangerous system actions"
        },
        {
            "task_type": "agent",
            "action_type": "agent_message",
            "approval_level": "agent",
            "approval_agent_id": judge_agent.id,
            "system_prompt": "Review agent messages for appropriateness and safety. Consider content, tone, and potential impact.",
            "description": "Agent approval for agent messages"
        },
        {
            "task_type": "ecosystem",
            "action_type": "data_export",
            "approval_level": "agent",
            "approval_agent_id": judge_agent.id,
            "system_prompt": "Review data export requests for security and privacy compliance.",
            "description": "Agent approval for data exports"
        },
        {
            "task_type": "system",
            "action_type": "analytics_cleanup",
            "approval_level": "auto",
            "approval_agent_id": None,
            "system_prompt": None,
            "description": "Auto-approval for analytics cleanup"
        },
        {
            "task_type": "agent",
            "action_type": "memory_update",
            "approval_level": "agent",
            "approval_agent_id": ethicist_agent.id,
            "system_prompt": "Review memory updates for ethical implications and potential bias.",
            "description": "Ethical review for memory updates"
        }
    ]
    
    for rule_data in rules:
        rule = EcosystemTaskApprovalRule(
            ecosystem_id=1,
            task_type=rule_data["task_type"],
            action_type=rule_data["action_type"],
            approval_level=rule_data["approval_level"],
            approval_agent_id=rule_data["approval_agent_id"],
            system_prompt=rule_data["system_prompt"],
            is_active=True
        )
        db.add(rule)
        print(f"✅ Created rule: {rule_data['description']}")
    
    db.commit()
    print(f"✅ Created {len(rules)} approval rules")

@pytest.mark.requires_running_api
async def test_approval_workflows_with_scheduler(db: Session):
    """Test various approval workflows using the APScheduler system."""
    print("\n🧪 Testing approval workflows with APScheduler...")
    
    # Initialize the task scheduler
    scheduler = UnifiedTaskScheduler()
    
    # Debug: Check what approval rules exist
    print("\n🔍 Debug: Checking existing approval rules...")
    rules = db.query(EcosystemTaskApprovalRule).filter(
        EcosystemTaskApprovalRule.ecosystem_id == 1
    ).all()
    print(f"Found {len(rules)} approval rules:")
    for rule in rules:
        print(f"  - {rule.task_type}/{rule.action_type}: {rule.approval_level}")
    
    test_cases = [
        {
            "name": "Auto-approval (analytics cleanup)",
            "task_type": "system",  # Use string instead of enum
            "action_type": "analytics_cleanup",
            "description": "Clean up old analytics data",
            "function_params": {"older_than_days": 30},
            "expected_level": "auto"
        },
        {
            "name": "Agent approval (agent message)",
            "task_type": "agent",  # Use string instead of enum
            "action_type": "agent_message",
            "description": "Send message to user",
            "function_params": {"agent_id": 1, "message": "Hello, how can I help you today?"},
            "expected_level": "agent"
        },
        {
            "name": "Manual approval (dangerous action)",
            "task_type": "system",  # Use string instead of enum
            "action_type": "dangerous_action",
            "description": "Execute dangerous system operation",
            "function_params": {"operation": "delete_all_data"},
            "expected_level": "manual"
        },
        {
            "name": "Ethical review (memory update)",
            "task_type": "agent",  # Use string instead of enum
            "action_type": "memory_update",
            "description": "Update agent memory with new information",
            "function_params": {"memory_key": "user_preferences", "value": "prefers formal communication"},
            "expected_level": "agent"
        }
    ]
    
    results = []
    
    for test_case in test_cases:
        print(f"\n📋 Testing: {test_case['name']}")
        
        # Create a scheduled task using the scheduler
        task_id = f"test_{uuid.uuid4().hex[:8]}"
        
        # Create the scheduled task
        scheduled_task = Task(
            task_id=task_id,
            ecosystem_id=1,
            created_by="test_user",
            provider="system",
            action_type=test_case["action_type"],
            description=test_case["description"],
            input_data=test_case["function_params"],
            scheduled_for=datetime.now(timezone.utc),
            status="scheduled",
            schedule="* * * * *",  # Run immediately
            priority=TaskPriority.NORMAL.value,
            task_type=TaskType.CUSTOM.value,
            task_category=TaskCategory.SYSTEM.value,
            function_name=test_case["action_type"],
            function_params=test_case["function_params"]
        )
        
        # Add task to scheduler
        scheduler.add_task(scheduled_task)
        
        # Create corresponding Task record in database
        task = Task(
            task_id=task_id,
            ecosystem_id=1,
            created_by="test_user",
            provider="system",
            action_type=test_case["action_type"],
            description=test_case["description"],
            input_data=test_case["function_params"],
            scheduled_for=datetime.now(timezone.utc),
            status="scheduled"
        )
        db.add(task)
        db.commit()
        
        # Debug: Check what rule should be found
        print(f"  Looking for rule: task_type='{test_case['task_type']}', action_type='{test_case['action_type']}'")
        found_rule = db.query(EcosystemTaskApprovalRule).filter(
            and_(
                EcosystemTaskApprovalRule.ecosystem_id == 1,
                EcosystemTaskApprovalRule.task_type == test_case["task_type"],
                EcosystemTaskApprovalRule.action_type == test_case["action_type"],
                EcosystemTaskApprovalRule.is_active == True
            )
        ).first()
        
        if found_rule:
            print(f"  ✅ Found rule: {found_rule.approval_level}")
        else:
            print(f"  ❌ No rule found")
        
        # Process approval using the task approval service
        result = await task_approval_service.process_task_approval(
            task_id=task_id,
            task_type=test_case["task_type"],
            action_type=test_case["action_type"],
            ecosystem_id=1,
            db=db
        )
        
        print(f"   Result: {result['approval_status']} ({result['approval_level']})")
        
        # Verify expected level
        if result['approval_level'] == test_case['expected_level']:
            print(f"   ✅ Expected level: {test_case['expected_level']}")
        else:
            print(f"   ❌ Expected {test_case['expected_level']}, got {result['approval_level']}")
        
        results.append({
            "test_case": test_case["name"],
            "result": result,
            "expected_level": test_case["expected_level"],
            "success": result['approval_level'] == test_case['expected_level']
        })
    
    return results

@pytest.mark.requires_running_api
def test_settings_ui_integration(db: Session, jwt_token: str):
    """Test settings UI integration via API."""
    print("\n⚙️  Testing settings UI integration...")
    
    headers = {"Authorization": f"Bearer {jwt_token}"}
    
    # Test getting approval rules
    try:
        response = requests.get(f"{API_BASE_URL}/api/tasks/ecosystem/1/approval-rules", headers=headers)
        if response.status_code == 200:
            rules = response.json()
            print(f"✅ Retrieved {len(rules)} approval rules via API")
            for rule in rules:
                print(f"   - {rule['task_type']}/{rule['action_type']}: {rule['approval_level']}")
        else:
            print(f"❌ Failed to get approval rules: {response.status_code}")
    except Exception as e:
        print(f"❌ API test failed: {e}")
    
    # Test creating a new rule via API
    try:
        new_rule = {
            "task_type": "system",
            "action_type": "test_action",
            "approval_level": "manual",
            "approval_agent_id": None,
            "system_prompt": "Test prompt for manual approval",
            "is_active": True
        }
        
        response = requests.post(
            f"{API_BASE_URL}/api/tasks/ecosystem/1/approval-rules",
            json=new_rule,
            headers=headers
        )
        
        if response.status_code == 200:
            print("✅ Successfully created new approval rule via API")
        else:
            print(f"❌ Failed to create rule: {response.status_code}")
    except Exception as e:
        print(f"❌ API rule creation failed: {e}")

@pytest.mark.requires_running_api
def test_pending_approvals(jwt_token: str):
    """Test pending approvals functionality."""
    print("\n⏳ Testing pending approvals...")
    
    headers = {"Authorization": f"Bearer {jwt_token}"}
    
    try:
        response = requests.get(f"{API_BASE_URL}/api/tasks/approvals/pending", headers=headers)
        if response.status_code == 200:
            pending = response.json()
            print(f"✅ Found {len(pending)} pending approvals")
            for approval in pending:
                print(f"   - Task {approval['task_id']}: {approval['approval_status']}")
        else:
            print(f"❌ Failed to get pending approvals: {response.status_code}")
    except Exception as e:
        print(f"❌ Pending approvals test failed: {e}")

@pytest.mark.requires_running_api
async def test_ethical_review(db: Session, ethicist_agent: Agent):
    """Test ethical review functionality."""
    print("\n🧠 Testing ethical review...")
    
    # Create a test task for ethical review
    task_id = f"test_ethical_{uuid.uuid4().hex[:8]}"
    task = Task(
        task_id=task_id,
        ecosystem_id=1,
        created_by="test_user",
        provider="system",
        action_type="memory_update",
        description="Update agent memory with potentially sensitive information",
        input_data={"memory_key": "user_behavior", "value": "user shows preference for certain content"},
        scheduled_for=datetime.now(timezone.utc),
        status="scheduled"
    )
    db.add(task)
    db.commit()
    
    # Get ethical review
    ethical_result = await task_approval_service.get_ethical_review(
        task_id=task_id,
        ethicist_agent_id=ethicist_agent.id,
        db=db
    )
    
    print(f"✅ Ethical review result: {ethical_result}")
    return ethical_result

def generate_test_report(results):
    """Generate a comprehensive test report."""
    print("\n📊 Test Report")
    print("=" * 60)
    
    total_tests = len(results)
    successful_tests = sum(1 for r in results if r['success'])
    
    print(f"Total Tests: {total_tests}")
    print(f"Successful: {successful_tests}")
    print(f"Failed: {total_tests - successful_tests}")
    print(f"Success Rate: {(successful_tests/total_tests)*100:.1f}%")
    
    print("\nDetailed Results:")
    for result in results:
        status = "✅" if result['success'] else "❌"
        print(f"{status} {result['test_case']}")
        print(f"   Expected: {result['expected_level']}")
        print(f"   Actual: {result['result']['approval_level']}")
        print(f"   Status: {result['result']['approval_status']}")
    
    return successful_tests == total_tests

async def main():
    """Main test function."""
    print("🧪 Complex Task Approval System Test")
    print("=" * 60)
    
    # Test API connectivity
    if not test_api_connectivity():
        print("❌ Cannot proceed without API connectivity")
        return False
    
    # Get database session
    db: Session = next(get_db())
    
    try:
        # Create system agents
        judge_agent, ethicist_agent = create_system_agents(db)
        
        # Create complex approval rules
        create_complex_approval_rules(db, judge_agent, ethicist_agent)
        
        # Test approval workflows with scheduler
        results = await test_approval_workflows_with_scheduler(db)
        
        # Test ethical review
        ethical_result = await test_ethical_review(db, ethicist_agent)
        
        # Create test user and JWT token for API testing
        jwt_token = create_test_user_and_token(db)
        
        # Test settings UI integration
        test_settings_ui_integration(db, jwt_token)
        
        # Test pending approvals
        test_pending_approvals(jwt_token)
        
        # Generate report
        success = generate_test_report(results)
        
        if success:
            print("\n🎉 All tests passed! Task approval system is working correctly.")
        else:
            print("\n⚠️  Some tests failed. Please review the results above.")
        
        return success
        
    except Exception as e:
        print(f"❌ Test failed with error: {e}")
        import traceback
        traceback.print_exc()
        return False
    finally:
        db.close()

if __name__ == "__main__":
    success = asyncio.run(main())
    sys.exit(0 if success else 1) 