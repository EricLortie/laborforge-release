#!/usr/bin/env python3
"""
Development Environment Setup Script

This script sets up the development environment for testing Phase 2.
It generates OAuth2 secrets and creates a .env file for Docker Compose.
"""

import os
import sys
import secrets
from pathlib import Path

def generate_secure_secret(length: int = 32) -> str:
    """Generate a cryptographically secure random secret"""
    return secrets.token_urlsafe(length)

def generate_encryption_key(length: int = 32) -> str:
    """Generate a secure encryption key for n8n"""
    return secrets.token_urlsafe(length)

def generate_admin_password(length: int = 16) -> str:
    """Generate a secure admin password for n8n"""
    alphabet = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789!@#$%^&*"
    return ''.join(secrets.choice(alphabet) for _ in range(length))

def create_env_file():
    """Create .env file with only the OAuth2 secrets needed for n8n"""
    env_path = Path("docker/.env")
    
    if env_path.exists():
        print("⚠️  docker/.env file already exists. Backing up to docker/.env.backup")
        env_path.rename("docker/.env.backup")
    
    # Generate secrets
    oauth2_client_secret = generate_secure_secret(32)
    encryption_key = generate_encryption_key(32)
    admin_password = generate_admin_password(16)
    
    print("🔐 Generated secrets:")
    print(f"   OAuth2 Client Secret: {oauth2_client_secret}")
    print(f"   Encryption Key: {encryption_key}")
    print(f"   Admin Password: {admin_password}")
    
    # Create minimal .env file with only what's needed for OAuth2/n8n
    env_content = f"""# Copy to .env or set in your environment
DATABASE_URL=sqlite:///data/app.db

# OAuth2 Configuration for n8n Integration
N8N_OAUTH_CLIENT_SECRET={oauth2_client_secret}
N8N_OAUTH_ENCRYPTION_KEY={encryption_key}

# n8n Admin Credentials
N8N_ADMIN_USER=admin
N8N_ADMIN_PASSWORD={admin_password}
"""
    
    with open(env_path, 'w') as f:
        f.write(env_content)
    
    print(f"✅ Created docker/.env file with OAuth2 secrets")
    print("⚠️  Keep these secrets secure and don't commit them to version control!")

def main():
    """Main function"""
    print("🚀 Setting up OAuth2 secrets for n8n integration...")
    print("=" * 50)
    
    # Create .env file with OAuth2 secrets
    create_env_file()
    
    print("\n📋 Next steps:")
    print("1. Start the services: docker-compose -f docker/docker-compose.dev.yml up -d")
    print("2. Apply database migration: docker-compose -f docker/docker-compose.dev.yml exec api alembic upgrade head")
    print("3. Seed the database: docker-compose -f docker/docker-compose.dev.yml exec api python -m modules.seed_complete_database")
    print("4. Access the application:")
    print("   - Frontend: http://localhost:3000")
    print("   - API: http://localhost:8000")
    print("   - n8n: http://localhost:5678 (admin / <generated_password>)")
    
    print("\n🎉 OAuth2 secrets setup complete!")

if __name__ == "__main__":
    main()
