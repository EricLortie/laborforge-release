#!/usr/bin/env python3
"""
OAuth2 Secrets Generation Script

This script generates secure OAuth2 client secrets and encryption keys
and integrates them into the seeding process.
"""

import os
import sys
import secrets
import string
from pathlib import Path

# Add the project root to the Python path
project_root = Path(__file__).parent.parent
sys.path.insert(0, str(project_root))

def generate_secure_secret(length: int = 32) -> str:
    """Generate a cryptographically secure random secret"""
    return secrets.token_urlsafe(length)

def generate_encryption_key(length: int = 32) -> str:
    """Generate a secure encryption key for n8n"""
    return secrets.token_urlsafe(length)

def generate_admin_password(length: int = 16) -> str:
    """Generate a secure admin password for n8n"""
    # Use a mix of letters, digits, and some special characters
    alphabet = string.ascii_letters + string.digits + "!@#$%^&*"
    return ''.join(secrets.choice(alphabet) for _ in range(length))

def update_env_file(secrets_dict: dict, env_file_path: str = ".env"):
    """Update .env file with generated secrets"""
    env_path = Path(env_file_path)
    
    # Read existing .env file if it exists
    existing_lines = []
    if env_path.exists():
        with open(env_path, 'r') as f:
            existing_lines = f.readlines()
    
    # Create a dictionary of existing environment variables
    existing_vars = {}
    for line in existing_lines:
        if '=' in line and not line.strip().startswith('#'):
            key, value = line.strip().split('=', 1)
            existing_vars[key] = value
    
    # Update with new secrets
    for key, value in secrets_dict.items():
        existing_vars[key] = value
    
    # Write back to .env file
    with open(env_path, 'w') as f:
        # Write comments
        f.write("# OAuth2 Configuration for n8n Integration\n")
        f.write("# Generated automatically by generate_oauth2_secrets.py\n")
        f.write("# DO NOT SHARE THESE VALUES PUBLICLY\n\n")
        
        # Write OAuth2 secrets
        f.write("# OAuth2 Client Secret for n8n integration\n")
        f.write(f"N8N_OAUTH_CLIENT_SECRET={existing_vars.get('N8N_OAUTH_CLIENT_SECRET', secrets_dict['N8N_OAUTH_CLIENT_SECRET'])}\n\n")
        
        f.write("# n8n Encryption Key (32 characters)\n")
        f.write(f"N8N_OAUTH_ENCRYPTION_KEY={existing_vars.get('N8N_OAUTH_ENCRYPTION_KEY', secrets_dict['N8N_OAUTH_ENCRYPTION_KEY'])}\n\n")
        
        f.write("# n8n Admin Credentials\n")
        f.write(f"N8N_ADMIN_USER={existing_vars.get('N8N_ADMIN_USER', 'admin')}\n")
        f.write(f"N8N_ADMIN_PASSWORD={existing_vars.get('N8N_ADMIN_PASSWORD', secrets_dict['N8N_ADMIN_PASSWORD'])}\n\n")
        
        # Write other existing variables
        f.write("# Other Environment Variables\n")
        for key, value in existing_vars.items():
            if key not in ['N8N_OAUTH_CLIENT_SECRET', 'N8N_OAUTH_ENCRYPTION_KEY', 'N8N_ADMIN_USER', 'N8N_ADMIN_PASSWORD']:
                f.write(f"{key}={value}\n")

def generate_secrets():
    """Generate all required OAuth2 secrets"""
    print("🔐 Generating OAuth2 secrets...")
    
    secrets_dict = {
        'N8N_OAUTH_CLIENT_SECRET': generate_secure_secret(32),
        'N8N_OAUTH_ENCRYPTION_KEY': generate_encryption_key(32),
        'N8N_ADMIN_PASSWORD': generate_admin_password(16)
    }
    
    print("✅ Generated secrets:")
    print(f"   OAuth2 Client Secret: {secrets_dict['N8N_OAUTH_CLIENT_SECRET']}")
    print(f"   Encryption Key: {secrets_dict['N8N_OAUTH_ENCRYPTION_KEY']}")
    print(f"   Admin Password: {secrets_dict['N8N_ADMIN_PASSWORD']}")
    
    return secrets_dict

def main():
    """Main function"""
    import argparse
    
    parser = argparse.ArgumentParser(description="Generate OAuth2 secrets for n8n integration")
    parser.add_argument("--env-file", default=".env", help="Path to .env file")
    parser.add_argument("--update-env", action="store_true", help="Update .env file with generated secrets")
    parser.add_argument("--show-only", action="store_true", help="Only show generated secrets, don't update files")
    
    args = parser.parse_args()
    
    # Generate secrets
    secrets_dict = generate_secrets()
    
    if args.show_only:
        print("\n📋 Generated secrets (copy these to your .env file):")
        for key, value in secrets_dict.items():
            print(f"{key}={value}")
    elif args.update_env:
        # Update .env file
        update_env_file(secrets_dict, args.env_file)
        print(f"\n✅ Updated {args.env_file} with generated secrets")
        print("⚠️  Please keep these values secure and don't share them publicly!")
    else:
        print("\n📋 Generated secrets:")
        for key, value in secrets_dict.items():
            print(f"{key}={value}")
        print("\n💡 Use --update-env to automatically update your .env file")
        print("💡 Use --show-only to just display the secrets")

if __name__ == "__main__":
    main()

