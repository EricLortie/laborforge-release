#!/usr/bin/env python3
"""
Comprehensive diagnostic script for conversation and message issues.
Checks:
1. Conversations and their message_count field
2. Actual messages in the database
3. Conversation-message relationships
4. Orphaned messages
5. Recent activity
"""
import sys
import os
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

from sqlalchemy import create_engine, func, desc
from sqlalchemy.orm import sessionmaker
from modules.models import Conversation, Message, Agent, User
from modules.database import get_database_url
from datetime import datetime, timedelta

# Create engine and session
engine = create_engine(get_database_url())
Session = sessionmaker(bind=engine)
db = Session()

print("\n" + "="*120)
print("CONVERSATION & MESSAGE DIAGNOSTIC REPORT")
print("="*120)

try:
    # 1. Check total counts
    print("\n### 1. DATABASE TOTALS ###")
    total_conversations = db.query(Conversation).count()
    total_messages = db.query(Message).count()
    print(f"  Total Conversations: {total_conversations}")
    print(f"  Total Messages: {total_messages}")
    
    # 2. Check conversations with message_count field vs actual messages
    print("\n### 2. MESSAGE_COUNT FIELD vs ACTUAL MESSAGES ###")
    conversations_with_stored_count = db.query(Conversation).filter(Conversation.message_count > 0).count()
    print(f"  Conversations with message_count > 0: {conversations_with_stored_count}")
    
    # Check for discrepancies
    print("\n  Checking for discrepancies...")
    discrepancies = []
    all_convs = db.query(Conversation).all()
    for conv in all_convs:
        actual_count = db.query(Message).filter(Message.conversation_id == conv.id).count()
        stored_count = conv.message_count or 0
        if actual_count != stored_count:
            discrepancies.append({
                'id': conv.id,
                'stored': stored_count,
                'actual': actual_count,
                'diff': actual_count - stored_count
            })
    
    if discrepancies:
        print(f"  Found {len(discrepancies)} conversations with discrepancies:")
        for disc in discrepancies[:10]:  # Show first 10
            print(f"    Conv ID {disc['id']}: stored={disc['stored']}, actual={disc['actual']}, diff={disc['diff']}")
    else:
        print("  No discrepancies found!")
    
    # 3. Recent conversations
    print("\n### 3. MOST RECENT CONVERSATIONS (Last 10) ###")
    recent_convs = db.query(Conversation).order_by(desc(Conversation.updated_at)).limit(10).all()
    
    for conv in recent_convs:
        actual_msg_count = db.query(Message).filter(Message.conversation_id == conv.id).count()
        agent = db.query(Agent).filter(Agent.id == conv.agent_id).first()
        
        # Get first and last message
        first_msg = db.query(Message).filter(
            Message.conversation_id == conv.id
        ).order_by(Message.created_at.asc()).first()
        
        last_msg = db.query(Message).filter(
            Message.conversation_id == conv.id
        ).order_by(desc(Message.created_at)).first()
        
        print(f"\n  Conversation #{conv.id}")
        print(f"    Agent: {agent.name if agent else 'Unknown'}")
        print(f"    Type: {conv.conversation_type}")
        print(f"    Status: {conv.status}")
        print(f"    Created: {conv.created_at}")
        print(f"    Updated: {conv.updated_at}")
        print(f"    Stored message_count: {conv.message_count}")
        print(f"    Actual messages in DB: {actual_msg_count}")
        if first_msg:
            print(f"    First message: ({first_msg.role}) {first_msg.content[:80]}...")
        else:
            print(f"    First message: NONE")
        if last_msg:
            print(f"    Last message: ({last_msg.role}) {last_msg.content[:80]}...")
        else:
            print(f"    Last message: NONE")
    
    # 4. Check for orphaned messages
    print("\n### 4. ORPHANED MESSAGES CHECK ###")
    orphaned_messages = db.query(Message).filter(
        ~Message.conversation_id.in_(db.query(Conversation.id))
    ).count()
    print(f"  Orphaned messages (messages without valid conversation): {orphaned_messages}")
    
    if orphaned_messages > 0:
        orphans = db.query(Message).filter(
            ~Message.conversation_id.in_(db.query(Conversation.id))
        ).limit(5).all()
        print("  First 5 orphaned messages:")
        for msg in orphans:
            print(f"    Message ID: {msg.id}, Conversation ID: {msg.conversation_id}, Role: {msg.role}")
    
    # 5. Recent messages
    print("\n### 5. MOST RECENT MESSAGES (Last 15) ###")
    recent_messages = db.query(Message).order_by(desc(Message.created_at)).limit(15).all()
    
    for msg in recent_messages:
        conv = db.query(Conversation).filter(Conversation.id == msg.conversation_id).first()
        agent = db.query(Agent).filter(Agent.id == conv.agent_id).first() if conv else None
        
        print(f"\n  Message #{msg.id}")
        print(f"    Conversation: #{msg.conversation_id}")
        print(f"    Agent: {agent.name if agent else 'Unknown'}")
        print(f"    Role: {msg.role}")
        print(f"    Sender: {msg.sender}")
        print(f"    Created: {msg.created_at}")
        print(f"    Content: {msg.content[:100]}...")
    
    # 6. Activity in last hour
    print("\n### 6. RECENT ACTIVITY (Last Hour) ###")
    one_hour_ago = datetime.utcnow() - timedelta(hours=1)
    
    recent_convs_created = db.query(Conversation).filter(
        Conversation.created_at >= one_hour_ago
    ).count()
    
    recent_convs_updated = db.query(Conversation).filter(
        Conversation.updated_at >= one_hour_ago
    ).count()
    
    recent_messages_created = db.query(Message).filter(
        Message.created_at >= one_hour_ago
    ).count()
    
    print(f"  Conversations created: {recent_convs_created}")
    print(f"  Conversations updated: {recent_convs_updated}")
    print(f"  Messages created: {recent_messages_created}")
    
    # 7. Message role distribution
    print("\n### 7. MESSAGE ROLE DISTRIBUTION ###")
    role_counts = db.query(
        Message.role,
        func.count(Message.id)
    ).group_by(Message.role).all()
    
    for role, count in role_counts:
        print(f"  {role}: {count}")
    
    # 8. Check for conversations with empty langgraph_thread_id
    print("\n### 8. LANGGRAPH THREAD ID CHECK ###")
    empty_thread_ids = db.query(Conversation).filter(
        (Conversation.langgraph_thread_id == None) | (Conversation.langgraph_thread_id == '')
    ).count()
    print(f"  Conversations with empty langgraph_thread_id: {empty_thread_ids}")
    
    if empty_thread_ids > 0:
        print("  WARNING: Conversations without thread IDs may not work correctly with streaming!")
    
    print("\n" + "="*120)
    print("END OF DIAGNOSTIC REPORT")
    print("="*120 + "\n")
    
except Exception as e:
    print(f"\nERROR: {e}")
    import traceback
    traceback.print_exc()
finally:
    db.close()

