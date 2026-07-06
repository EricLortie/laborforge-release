#!/usr/bin/env python3
"""
Test script for task approval functionality
"""
import asyncio
import sys
import os
import uuid
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from modules.database import get_db
from modules.models import (
    Agent, Task, EcosystemTaskApprovalRule, TaskApproval, 
    Ecosystem, User, UserEcosystemMembership
)
from modules.task_approval_service import task_approval_service
from sqlalchemy.orm import Session

async def test_task_approval_system():
    """Test the complete task approval system"""
    try:
        print("🧪 Testing task approval system...")
        
        # Get database session
        db: Session = next(get_db())
        
        # Test 1: Auto-approval (no rules)
        print("\n📋 Test 1: Auto-approval (no rules)")
        task_id_1 = f"test_auto_approval_{uuid.uuid4().hex[:8]}"
        
        # Create a test task
        task1 = Task(
            task_id=task_id_1,
            ecosystem_id=1,  # Admin ecosystem
            created_by="test_user",
            provider="system",
            action_type="test_action",
            description="Test task for auto-approval",
            input_data={},
            scheduled_for=datetime.now(timezone.utc),
            status="scheduled",
            task_type="agent"
        )
        db.add(task1)
        db.commit()
        
        # Process approval
        result1 = await task_approval_service.process_task_approval(
            task_id=task_id_1,
            task_type="agent",
            action_type="test_action",
            ecosystem_id=1,
            db=db
        )
        
        print(f"✅ Auto-approval result: {result1}")
        
        # Test 2: Agent approval
        print("\n📋 Test 2: Agent approval")
        
        # Find Judge Agent
        judge_agent = db.query(Agent).filter(Agent.slug == "admin-judge").first()
        if not judge_agent:
            print("❌ Judge Agent not found, creating one...")
            judge_agent = Agent(
                slug="admin-judge",
                name="Judge Agent",
                persona="Impartial judge for task approval",
                instructions="You are a fair and impartial judge. Review tasks and approve or reject them based on safety, security, and ecosystem impact. Always respond with APPROVE or REJECT followed by your reasoning.",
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
        
        # Create approval rule
        approval_rule = EcosystemTaskApprovalRule(
            ecosystem_id=1,
            task_type="agent",
            action_type="agent_message",
            approval_level="agent",
            approval_agent_id=judge_agent.id,
            system_prompt="You are a task approval agent. Review the task and respond with APPROVE or REJECT followed by your reasoning.",
            is_active=True
        )
        db.add(approval_rule)
        db.commit()
        
        # Create test task
        task_id_2 = f"test_agent_approval_{uuid.uuid4().hex[:8]}"
        task2 = Task(
            task_id=task_id_2,
            ecosystem_id=1,
            created_by="test_user",
            provider="system",
            action_type="agent_message",
            description="Test task for agent approval",
            input_data={"agent_id": 1, "message": "Hello"},
            scheduled_for=datetime.now(timezone.utc),
            status="scheduled",
            task_type="agent"
        )
        db.add(task2)
        db.commit()
        
        # Process approval
        result2 = await task_approval_service.process_task_approval(
            task_id=task_id_2,
            task_type="agent",
            action_type="agent_message",
            ecosystem_id=1,
            db=db
        )
        
        print(f"✅ Agent approval result: {result2}")
        
        # Test 3: Manual approval
        print("\n📋 Test 3: Manual approval")
        
        # Create manual approval rule
        manual_rule = EcosystemTaskApprovalRule(
            ecosystem_id=1,
            task_type="system",
            action_type="dangerous_action",
            approval_level="manual",
            is_active=True
        )
        db.add(manual_rule)
        db.commit()
        
        # Create test task
        task_id_3 = f"test_manual_approval_{uuid.uuid4().hex[:8]}"
        task3 = Task(
            task_id=task_id_3,
            ecosystem_id=1,
            created_by="test_user",
            provider="system",
            action_type="dangerous_action",
            description="Test task for manual approval",
            input_data={},
            scheduled_for=datetime.now(timezone.utc),
            status="scheduled",
            task_type="system"
        )
        db.add(task3)
        db.commit()
        
        # Process approval
        result3 = await task_approval_service.process_task_approval(
            task_id=task_id_3,
            task_type="system",
            action_type="dangerous_action",
            ecosystem_id=1,
            db=db
        )
        
        print(f"✅ Manual approval result: {result3}")
        
        # Test 4: Ethical review
        print("\n📋 Test 4: Ethical review")
        
        # Find or create Ethicist Agent
        ethicist_agent = db.query(Agent).filter(Agent.slug == "admin-ethicist").first()
        if not ethicist_agent:
            print("❌ Ethicist Agent not found, creating one...")
            ethicist_agent = Agent(
                slug="admin-ethicist",
                name="Ethicist Agent",
                persona="Ethical review specialist",
                instructions="You are an ethical review agent. Analyze tasks for ethical implications, potential harm, fairness, privacy concerns, and societal impact. Provide detailed ethical analysis.",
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
        
        # Get ethical review for task2
        ethical_result = await task_approval_service.get_ethical_review(
            task_id=task_id_2,
            ethicist_agent_id=ethicist_agent.id,
            db=db
        )
        
        print(f"✅ Ethical review result: {ethical_result}")
        
        # Test 5: Check approval records
        print("\n📋 Test 5: Check approval records")
        
        approvals = db.query(TaskApproval).all()
        print(f"✅ Found {len(approvals)} approval records:")
        for approval in approvals:
            print(f"   - Task {approval.task_id}: {approval.approval_status} ({approval.approval_level})")
            if approval.approval_message:
                print(f"     Message: {approval.approval_message[:100]}...")
            if approval.ethical_review_message:
                print(f"     Ethical Review: {approval.ethical_review_message[:100]}...")
        
        # Test 6: Check approval rules
        print("\n📋 Test 6: Check approval rules")
        
        rules = db.query(EcosystemTaskApprovalRule).all()
        print(f"✅ Found {len(rules)} approval rules:")
        for rule in rules:
            print(f"   - {rule.task_type}/{rule.action_type}: {rule.approval_level}")
            if rule.approval_agent_id:
                agent = db.query(Agent).filter(Agent.id == rule.approval_agent_id).first()
                print(f"     Agent: {agent.name if agent else 'Unknown'}")
        
        print("\n🎉 Task approval system test completed successfully!")
        
    except Exception as e:
        print(f"❌ Task approval test failed: {e}")
        import traceback
        traceback.print_exc()
    finally:
        db.close()

if __name__ == "__main__":
    asyncio.run(test_task_approval_system()) 