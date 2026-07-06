#!/usr/bin/env python3
"""
Generate cryptographically strong secrets for production deployment.

Usage:
    python scripts/security/generate_secrets.py [--output .env.production]
"""

import secrets
import base64
import argparse
import sys
from cryptography.fernet import Fernet


def generate_strong_secret(length: int = 64) -> str:
    """Generate cryptographically strong secret"""
    return base64.urlsafe_b64encode(secrets.token_bytes(length)).decode('utf-8')


def generate_encryption_key() -> str:
    """Generate Fernet encryption key"""
    return Fernet.generate_key().decode('utf-8')


def generate_api_key(prefix: str = "lf") -> str:
    """Generate API key with prefix"""
    random_part = secrets.token_urlsafe(32)
    return f"{prefix}_{random_part}"


def main():
    parser = argparse.ArgumentParser(description='Generate production secrets')
    parser.add_argument('--output', help='Output file path', default=None)
    parser.add_argument('--format', choices=['env', 'json', 'yaml'], default='env')
    args = parser.parse_args()
    
    # Generate secrets
    secrets_data = {
        'AUTH_SECRET': generate_strong_secret(),
        'REFRESH_SECRET': generate_strong_secret(),
        'ENCRYPTION_KEY': generate_encryption_key(),
        'DATABASE_ENCRYPTION_KEY': generate_encryption_key(),
        'REDIS_PASSWORD': generate_strong_secret(32),
        'DATABASE_PASSWORD': generate_strong_secret(32),
        'ADMIN_API_KEY': generate_api_key('lf_admin'),
    }
    
    # Format output
    if args.format == 'env':
        output = "# LaborForge Production Secrets\n"
        output += "# Generated: " + secrets.token_hex(8) + "\n"
        output += "# ⚠️  CRITICAL: DO NOT COMMIT TO VERSION CONTROL\n\n"
        
        for key, value in secrets_data.items():
            output += f"{key}={value}\n"
        
        output += "\n# Additional required environment variables:\n"
        output += "ENVIRONMENT=production\n"
        output += "DATABASE_URL=postgresql+psycopg2://user:${DATABASE_PASSWORD}@postgres:5432/app_db?sslmode=require\n"
        output += "REDIS_URL=redis://:${REDIS_PASSWORD}@redis:6379\n"
    
    elif args.format == 'json':
        import json
        output = json.dumps(secrets_data, indent=2)
    
    elif args.format == 'yaml':
        output = "# LaborForge Production Secrets\n"
        for key, value in secrets_data.items():
            output += f"{key}: \"{value}\"\n"
    
    # Output
    if args.output:
        with open(args.output, 'w') as f:
            f.write(output)
        print(f"✅ Secrets written to {args.output}")
        print(f"⚠️  WARNING: Keep this file secure and DO NOT commit to git!")
    else:
        print("=== LaborForge Production Secrets ===\n")
        print(output)
        print("\n⚠️  IMPORTANT: Store these in a secure secrets manager")
        print("⚠️  NEVER commit these to version control")
        print("\nTo save to file, use: --output .env.production")


if __name__ == "__main__":
    main()
