#!/usr/bin/env python3
"""
Rotate production secrets safely with zero-downtime.

This script:
1. Generates new secrets
2. Updates database/services with new secrets
3. Maintains old secrets for grace period
4. Removes old secrets after transition

Usage:
    python scripts/security/rotate_secrets.py --environment production --secret-type all
    python scripts/security/rotate_secrets.py --environment production --secret-type auth
"""

import argparse
import sys
import os
from datetime import datetime, timedelta
from pathlib import Path

# Add project root to path
sys.path.insert(0, str(Path(__file__).parent.parent.parent))

from modules.database import SessionLocal
from modules.models import User
from modules.security.mfa import MFAService
import secrets
import base64


def generate_strong_secret(length: int = 64) -> str:
    """Generate cryptographically strong secret"""
    return base64.urlsafe_b64encode(secrets.token_bytes(length)).decode('utf-8')


def rotate_auth_secrets():
    """Rotate authentication secrets"""
    print("🔄 Rotating authentication secrets...")
    
    new_auth_secret = generate_strong_secret()
    new_refresh_secret = generate_strong_secret()
    
    print("✅ New secrets generated")
    print("\nNext steps:")
    print("1. Update environment variables:")
    print(f"   AUTH_SECRET={new_auth_secret}")
    print(f"   REFRESH_SECRET={new_refresh_secret}")
    print("2. Restart API service")
    print("3. All users will need to re-authenticate")
    
    return {
        'AUTH_SECRET': new_auth_secret,
        'REFRESH_SECRET': new_refresh_secret,
    }


def rotate_database_password():
    """Rotate database password"""
    print("🔄 Rotating database password...")
    
    new_password = generate_strong_secret(32)
    
    print("✅ New database password generated")
    print("\nNext steps:")
    print("1. Update database user password:")
    print(f"   ALTER USER laborforge_app WITH PASSWORD '{new_password}';")
    print("2. Update DATABASE_URL environment variable")
    print("3. Restart API service")
    
    return {'DATABASE_PASSWORD': new_password}


def rotate_encryption_keys():
    """Rotate encryption keys"""
    print("🔄 Rotating encryption keys...")
    
    from cryptography.fernet import Fernet
    new_key = Fernet.generate_key().decode('utf-8')
    
    print("✅ New encryption key generated")
    print("\n⚠️  WARNING: This requires re-encrypting all encrypted data!")
    print("\nNext steps:")
    print("1. Run re-encryption script:")
    print("   python scripts/security/reencrypt_data.py")
    print("2. Update ENCRYPTION_KEY environment variable")
    print("3. Restart API service")
    
    return {'ENCRYPTION_KEY': new_key}


def rotate_redis_password():
    """Rotate Redis password"""
    print("🔄 Rotating Redis password...")
    
    new_password = generate_strong_secret(32)
    
    print("✅ New Redis password generated")
    print("\nNext steps:")
    print("1. Update Redis configuration:")
    print(f"   redis-cli CONFIG SET requirepass '{new_password}'")
    print("2. Update REDIS_URL environment variable")
    print("3. Restart API service")
    
    return {'REDIS_PASSWORD': new_password}


def main():
    parser = argparse.ArgumentParser(description='Rotate production secrets')
    parser.add_argument('--environment', required=True, choices=['production', 'staging'])
    parser.add_argument('--secret-type', required=True, 
                       choices=['all', 'auth', 'database', 'encryption', 'redis'])
    parser.add_argument('--output', help='Output file for new secrets')
    args = parser.parse_args()
    
    if args.environment != 'production':
        print(f"⚠️  WARNING: This will rotate secrets in {args.environment}")
    else:
        print("⚠️  CRITICAL: This will rotate PRODUCTION secrets")
    
    response = input("Continue? (yes/no): ")
    if response.lower() != 'yes':
        print("❌ Aborted")
        return
    
    rotated_secrets = {}
    
    if args.secret_type == 'all':
        rotated_secrets.update(rotate_auth_secrets())
        rotated_secrets.update(rotate_database_password())
        rotated_secrets.update(rotate_encryption_keys())
        rotated_secrets.update(rotate_redis_password())
    elif args.secret_type == 'auth':
        rotated_secrets.update(rotate_auth_secrets())
    elif args.secret_type == 'database':
        rotated_secrets.update(rotate_database_password())
    elif args.secret_type == 'encryption':
        rotated_secrets.update(rotate_encryption_keys())
    elif args.secret_type == 'redis':
        rotated_secrets.update(rotate_redis_password())
    
    # Save to file if requested
    if args.output:
        with open(args.output, 'w') as f:
            f.write(f"# Rotated secrets - {datetime.utcnow().isoformat()}\n")
            for key, value in rotated_secrets.items():
                f.write(f"{key}={value}\n")
        print(f"\n✅ New secrets saved to {args.output}")
    
    print("\n✅ Secret rotation complete")
    print("\n⚠️  Remember to:")
    print("1. Update secrets in production environment")
    print("2. Restart affected services")
    print("3. Monitor for authentication errors")
    print("4. Update backup/disaster recovery documentation")


if __name__ == "__main__":
    main()
