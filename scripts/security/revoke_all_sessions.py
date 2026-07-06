#!/usr/bin/env python3
"""
Emergency script to revoke all user sessions.

Use cases:
- Security breach detected
- Credential compromise
- Emergency maintenance
- Force password reset

Usage:
    python scripts/security/revoke_all_sessions.py
    python scripts/security/revoke_all_sessions.py --user-id 123
    python scripts/security/revoke_all_sessions.py --ecosystem-id 1
"""

import argparse
import sys
from pathlib import Path
from datetime import datetime

# Add project root to path
sys.path.insert(0, str(Path(__file__).parent.parent.parent))

from modules.database import SessionLocal
from modules.models import User, UserEcosystemMembership
import redis
import os


def revoke_all_sessions_redis():
    """Revoke all sessions from Redis"""
    redis_url = os.getenv('REDIS_URL', 'redis://localhost:6379')
    redis_client = redis.from_url(redis_url)
    
    # Pattern match all session keys
    session_keys = redis_client.keys('session:*')
    user_session_keys = redis_client.keys('user_sessions:*')
    
    if session_keys:
        redis_client.delete(*session_keys)
    if user_session_keys:
        redis_client.delete(*user_session_keys)
    
    return len(session_keys)


def revoke_user_sessions(user_id: int):
    """Revoke all sessions for a specific user"""
    redis_url = os.getenv('REDIS_URL', 'redis://localhost:6379')
    redis_client = redis.from_url(redis_url)
    
    # Get user sessions
    user_sessions_key = f'user_sessions:{user_id}'
    session_ids = redis_client.smembers(user_sessions_key)
    
    # Delete each session
    for session_id in session_ids:
        redis_client.delete(f'session:{session_id}')
    
    # Delete user sessions set
    redis_client.delete(user_sessions_key)
    
    return len(session_ids)


def revoke_ecosystem_sessions(ecosystem_id: int):
    """Revoke all sessions for users in an ecosystem"""
    db = SessionLocal()
    
    try:
        # Get all users in ecosystem
        memberships = db.query(UserEcosystemMembership).filter_by(
            ecosystem_id=ecosystem_id
        ).all()
        
        total_revoked = 0
        for membership in memberships:
            revoked = revoke_user_sessions(membership.user_id)
            total_revoked += revoked
            print(f"  - Revoked {revoked} sessions for user {membership.user_id}")
        
        return total_revoked
        
    finally:
        db.close()


def force_password_reset_all():
    """Mark all users as requiring password reset"""
    db = SessionLocal()
    
    try:
        users = db.query(User).filter_by(is_active=True).all()
        
        for user in users:
            # Mark for password reset (requires adding field to User model)
            user.password_reset_required = True
        
        db.commit()
        return len(users)
        
    finally:
        db.close()


def main():
    parser = argparse.ArgumentParser(
        description='Revoke user sessions (EMERGENCY USE)',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  Revoke all sessions:
    python scripts/security/revoke_all_sessions.py

  Revoke specific user:
    python scripts/security/revoke_all_sessions.py --user-id 123

  Revoke ecosystem:
    python scripts/security/revoke_all_sessions.py --ecosystem-id 1

  Force password reset:
    python scripts/security/revoke_all_sessions.py --force-password-reset
"""
    )
    parser.add_argument('--user-id', type=int, help='Revoke sessions for specific user')
    parser.add_argument('--ecosystem-id', type=int, help='Revoke sessions for all users in ecosystem')
    parser.add_argument('--force-password-reset', action='store_true', help='Also require password reset')
    parser.add_argument('--yes', action='store_true', help='Skip confirmation prompt')
    args = parser.parse_args()
    
    # Confirm action
    if not args.yes:
        if args.user_id:
            message = f"Revoke all sessions for user {args.user_id}"
        elif args.ecosystem_id:
            message = f"Revoke all sessions for ecosystem {args.ecosystem_id}"
        else:
            message = "Revoke ALL user sessions"
        
        print(f"⚠️  WARNING: {message}")
        print("This will force all affected users to re-authenticate.")
        response = input("Continue? (yes/no): ")
        
        if response.lower() != 'yes':
            print("❌ Aborted")
            return 1
    
    # Execute revocation
    print(f"\n🔄 Revoking sessions at {datetime.utcnow().isoformat()}...")
    
    revoked_count = 0
    
    if args.user_id:
        revoked_count = revoke_user_sessions(args.user_id)
        print(f"✅ Revoked {revoked_count} sessions for user {args.user_id}")
    
    elif args.ecosystem_id:
        revoked_count = revoke_ecosystem_sessions(args.ecosystem_id)
        print(f"✅ Revoked {revoked_count} sessions for ecosystem {args.ecosystem_id}")
    
    else:
        revoked_count = revoke_all_sessions_redis()
        print(f"✅ Revoked {revoked_count} sessions (ALL USERS)")
    
    # Force password reset if requested
    if args.force_password_reset:
        print("\n🔄 Marking users for password reset...")
        user_count = force_password_reset_all()
        print(f"✅ {user_count} users marked for password reset")
    
    print("\n✅ Session revocation complete")
    print("\n📋 Next steps:")
    print("1. Monitor authentication errors")
    print("2. Communicate with affected users")
    print("3. Investigate root cause")
    print("4. Update incident response log")
    
    return 0


if __name__ == "__main__":
    sys.exit(main())
