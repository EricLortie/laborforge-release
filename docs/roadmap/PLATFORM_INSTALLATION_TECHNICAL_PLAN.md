# Platform Installation - Technical Implementation Plan

This document details the technical implementation steps for the self-installing LaborForge platform.

---

## Current State Analysis

### Existing Launcher Structure

```
installer/
├── launcher.py              # Main entry (442KB monolith)
│   └─ InstallerLauncher
│       ├─ show_main_menu()     # Current menu: 1-9 options
│       ├─ _compose_exec()      # Docker compose wrapper
│       └─ ... (many methods)
│
├── launcher_app/
│   ├── compose_utils.py     # Docker compose abstractions
│   ├── health_ops.py        # Health checking
│   ├── launcher_state.py    # State persistence
│   ├── env_config.py        # Environment configuration
│   └── cloud/               # GCP operations
│
├── cli/                     # Click CLI (alternative entry)
├── core/                    # Core installation logic
└── ops_cli.py              # Operations CLI
```

### Current Main Menu (launcher.py)

```
1. Docker Management (Local)
2. Dev Reset (Limited Docs)
3. Full Reset (Wipe + Reinstall + Seed)
4. Seed Database (Full Import)
5. Status & Health
6. Tests
7. Cloud Operations (GCP)
8. Advanced Tools
9. Exit
```

### What Needs to Change

1. **Platform State Detection** - Before showing menu, detect if this is a fresh install
2. **Install Option** - Add as menu option #0 or show before menu if FRESH
3. **Minimal Bootstrap** - Create bare minimum for Admin Agent to work
4. **Admin MCP Tools** - New MCP server for self-configuration

---

## Implementation Phases

## Phase 1: Platform State Detection

### 1.1 Create State Detector Module

```python
# installer/launcher_app/install/detector.py

from enum import Enum
from typing import Optional, Dict, Any
import os
import sys

class PlatformState(Enum):
    """Platform installation states."""
    FRESH = "fresh"           # No database, no config
    BOOTSTRAPPED = "bootstrapped"  # DB exists, tables exist, no config
    CONFIGURED = "configured"      # Admin agent exists, basic setup done
    OPERATIONAL = "operational"    # Full stack running, production ready
    ERROR = "error"               # Something is wrong

class StateDetector:
    """Detects the current platform installation state."""

    def __init__(self, project_root: str):
        self.project_root = project_root

    def detect(self) -> PlatformState:
        """Detect current platform state."""
        # 1. Check for config/database connection
        if not self._has_database_config():
            return PlatformState.FRESH

        # 2. Try to connect to database
        if not self._can_connect_database():
            return PlatformState.FRESH

        # 3. Check if migrations have run
        if not self._has_schema():
            return PlatformState.BOOTSTRAPPED

        # 4. Check for admin ecosystem
        if not self._has_admin_ecosystem():
            return PlatformState.BOOTSTRAPPED

        # 5. Check for configured LLM provider
        if not self._has_llm_provider():
            return PlatformState.CONFIGURED

        # 6. Check if core setup is complete
        if not self._is_core_setup_complete():
            return PlatformState.CONFIGURED

        return PlatformState.OPERATIONAL

    def _has_database_config(self) -> bool:
        """Check if DATABASE_URL is configured."""
        # Check .env file or environment
        env_file = os.path.join(self.project_root, ".env")
        if os.path.exists(env_file):
            with open(env_file) as f:
                content = f.read()
                if "DATABASE_URL" in content:
                    return True
        return bool(os.environ.get("DATABASE_URL"))

    def _can_connect_database(self) -> bool:
        """Try to connect to database."""
        try:
            from sqlalchemy import create_engine, text
            db_url = os.environ.get("DATABASE_URL", "")
            if not db_url:
                return False
            engine = create_engine(db_url)
            with engine.connect() as conn:
                conn.execute(text("SELECT 1"))
            return True
        except Exception:
            return False

    def _has_schema(self) -> bool:
        """Check if database tables exist."""
        try:
            from sqlalchemy import create_engine, text
            db_url = os.environ.get("DATABASE_URL")
            engine = create_engine(db_url)
            with engine.connect() as conn:
                # Check for ecosystems table
                result = conn.execute(text(
                    "SELECT EXISTS (SELECT 1 FROM information_schema.tables "
                    "WHERE table_name = 'ecosystems')"
                ))
                return result.scalar()
        except Exception:
            return False

    def _has_admin_ecosystem(self) -> bool:
        """Check if admin ecosystem exists."""
        try:
            from sqlalchemy import create_engine, text
            db_url = os.environ.get("DATABASE_URL")
            engine = create_engine(db_url)
            with engine.connect() as conn:
                result = conn.execute(text(
                    "SELECT id FROM ecosystems WHERE slug = 'admin'"
                ))
                return result.fetchone() is not None
        except Exception:
            return False

    def _has_llm_provider(self) -> bool:
        """Check if at least one LLM provider is configured."""
        try:
            from sqlalchemy import create_engine, text
            db_url = os.environ.get("DATABASE_URL")
            engine = create_engine(db_url)
            with engine.connect() as conn:
                result = conn.execute(text(
                    "SELECT id FROM api_keys WHERE provider_type = 'llm' "
                    "AND is_active = true LIMIT 1"
                ))
                return result.fetchone() is not None
        except Exception:
            return False

    def _is_core_setup_complete(self) -> bool:
        """Check if core setup wizard has been completed."""
        try:
            from sqlalchemy import create_engine, text
            db_url = os.environ.get("DATABASE_URL")
            engine = create_engine(db_url)
            with engine.connect() as conn:
                # Check platform_settings for setup_completed flag
                result = conn.execute(text(
                    "SELECT value FROM system_settings "
                    "WHERE key = 'setup_completed'"
                ))
                row = result.fetchone()
                return row and row[0] == "true"
        except Exception:
            return False

    def get_state_details(self) -> Dict[str, Any]:
        """Get detailed state information."""
        return {
            "state": self.detect().value,
            "has_database_config": self._has_database_config(),
            "can_connect_database": self._can_connect_database(),
            "has_schema": self._has_schema(),
            "has_admin_ecosystem": self._has_admin_ecosystem(),
            "has_llm_provider": self._has_llm_provider(),
            "is_core_setup_complete": self._is_core_setup_complete(),
        }
```

### 1.2 Integrate Into Launcher

```python
# Updates to installer/launcher.py

from installer.launcher_app.install.detector import StateDetector, PlatformState

class InstallerLauncher:
    def __init__(self):
        # ... existing init ...
        self._state_detector = StateDetector(str(self.project_root))

    def show_main_menu(self):
        """Show the main menu."""
        # Check platform state first
        state = self._state_detector.detect()

        if state == PlatformState.FRESH:
            # Show installation prompt first
            self._show_fresh_install_prompt()
            return

        # Existing menu logic...
        while True:
            print("\n" + "="*60)
            print("           LABORFORGE INSTALLER LAUNCHER")
            print("="*60)
            print(f"\nPlatform State: {state.value.upper()}")

            # Add install option as 0 if not fully operational
            if state != PlatformState.OPERATIONAL:
                print("\n0. Complete Platform Setup")

            print("\nAvailable Operations:")
            print("1. Docker Management (Local)")
            # ... rest of menu ...

    def _show_fresh_install_prompt(self):
        """Show prompt for fresh installation."""
        print("\n" + "="*60)
        print("           LABORFORGE - FRESH INSTALLATION")
        print("="*60)
        print("\nNo installation detected. Would you like to:")
        print("\n1. Install LaborForge (Recommended)")
        print("2. Connect to Existing Infrastructure")
        print("3. Exit")

        choice = input("\nSelect option: ").strip()
        if choice == "1":
            self._run_installation_wizard()
        elif choice == "2":
            self._run_external_services_wizard()
```

---

## Phase 2: Installation Wizard

### 2.1 Create Installation Wizard Module

```python
# installer/launcher_app/install/wizard.py

from dataclasses import dataclass
from typing import Optional, List
from enum import Enum
import os
import secrets

class InfrastructureMode(Enum):
    DOCKER = "docker"
    EXTERNAL = "external"
    KUBERNETES = "kubernetes"

class EcosystemArchitecture(Enum):
    UNIFIED = "unified"      # All in admin ecosystem
    SEPARATED = "separated"  # admin, brand, social separate

@dataclass
class InstallationConfig:
    """Configuration gathered during installation wizard."""
    install_path: str
    platform_name: str
    platform_domain: Optional[str]
    ecosystem_architecture: EcosystemArchitecture
    infrastructure_mode: InfrastructureMode

    # For Docker mode
    docker_network: str = "laborforge"

    # For external services
    database_url: Optional[str] = None
    redis_url: Optional[str] = None
    chroma_url: Optional[str] = None

    # Initial credentials
    admin_email: str = "admin@example.com"
    admin_password: Optional[str] = None

    # Generated values
    secret_key: Optional[str] = None

    def __post_init__(self):
        if not self.secret_key:
            self.secret_key = secrets.token_urlsafe(32)
        if not self.admin_password:
            self.admin_password = secrets.token_urlsafe(16)

class InstallationWizard:
    """Interactive installation wizard."""

    def __init__(self, project_root: str):
        self.project_root = project_root

    def run(self) -> Optional[InstallationConfig]:
        """Run the installation wizard."""
        print("\n" + "="*60)
        print("           LaborForge Installation Wizard")
        print("="*60)

        try:
            # Step 1: Installation path
            install_path = self._prompt_install_path()

            # Step 2: Platform name
            platform_name, platform_domain = self._prompt_platform_name()

            # Step 3: Ecosystem architecture
            ecosystem_arch = self._prompt_ecosystem_architecture()

            # Step 4: Infrastructure
            infra_mode, infra_config = self._prompt_infrastructure()

            # Step 5: Initial admin
            admin_email, admin_password = self._prompt_admin_credentials()

            # Create config
            config = InstallationConfig(
                install_path=install_path,
                platform_name=platform_name,
                platform_domain=platform_domain,
                ecosystem_architecture=ecosystem_arch,
                infrastructure_mode=infra_mode,
                admin_email=admin_email,
                admin_password=admin_password,
            )

            # Apply infrastructure-specific config
            if infra_config:
                config.database_url = infra_config.get("database_url")
                config.redis_url = infra_config.get("redis_url")
                config.chroma_url = infra_config.get("chroma_url")

            # Step 6: Confirmation
            if self._confirm_installation(config):
                return config

            return None

        except KeyboardInterrupt:
            print("\n\nInstallation cancelled.")
            return None

    def _prompt_install_path(self) -> str:
        """Prompt for installation path."""
        print("\n─────────────────────────────────────────")
        print("Step 1 of 5: Installation Location")
        print("─────────────────────────────────────────")

        default_path = self.project_root
        print(f"\nWhere should LaborForge be installed?")
        print(f"[Press Enter for default: {default_path}]")

        path = input("\nInstallation path: ").strip()
        return path if path else default_path

    def _prompt_platform_name(self) -> tuple:
        """Prompt for platform name."""
        print("\n─────────────────────────────────────────")
        print("Step 2 of 5: Platform Identity")
        print("─────────────────────────────────────────")

        print("\nWhat would you like to name your platform?")
        print("[This appears in the UI header]")
        name = input("\nPlatform name [LaborForge]: ").strip()
        name = name if name else "LaborForge"

        print("\nOptional: What domain will this be hosted at?")
        print("[Leave blank for localhost]")
        domain = input("Domain (e.g., agents.company.com): ").strip()
        domain = domain if domain else None

        return name, domain

    def _prompt_ecosystem_architecture(self) -> EcosystemArchitecture:
        """Prompt for ecosystem architecture."""
        print("\n─────────────────────────────────────────")
        print("Step 3 of 5: Ecosystem Architecture")
        print("─────────────────────────────────────────")

        print("\nHow should system ecosystems be organized?")
        print("\n1. Unified (Recommended for small deployments)")
        print("   └─ Single 'admin' ecosystem with all system agents")
        print("\n2. Separated (Recommended for production)")
        print("   └─ admin: Platform management")
        print("   └─ brand: Public identity, branding")
        print("   └─ social: The Lofts, agent social features")

        choice = input("\nSelect [1/2]: ").strip()
        if choice == "2":
            return EcosystemArchitecture.SEPARATED
        return EcosystemArchitecture.UNIFIED

    def _prompt_infrastructure(self) -> tuple:
        """Prompt for infrastructure mode."""
        print("\n─────────────────────────────────────────")
        print("Step 4 of 5: Infrastructure")
        print("─────────────────────────────────────────")

        # Detect Docker
        docker_available = self._check_docker()

        if docker_available:
            print("\n✓ Docker detected")
        else:
            print("\n✗ Docker not detected")

        print("\nInfrastructure options:")
        print("\n1. Docker Compose (Recommended)")
        print("   └─ PostgreSQL, Redis, ChromaDB in containers")

        print("\n2. External Services")
        print("   └─ Provide connection strings")

        print("\n3. Kubernetes (Advanced)")
        print("   └─ Generate Helm chart")

        choice = input("\nSelect [1/2/3]: ").strip()

        if choice == "2":
            config = self._prompt_external_services()
            return InfrastructureMode.EXTERNAL, config
        elif choice == "3":
            return InfrastructureMode.KUBERNETES, None

        return InfrastructureMode.DOCKER, None

    def _prompt_external_services(self) -> dict:
        """Prompt for external service connection strings."""
        print("\nEnter connection strings for external services:")

        db_url = input("PostgreSQL URL: ").strip()
        redis_url = input("Redis URL [optional]: ").strip()
        chroma_url = input("ChromaDB URL [optional]: ").strip()

        return {
            "database_url": db_url or None,
            "redis_url": redis_url or None,
            "chroma_url": chroma_url or None,
        }

    def _prompt_admin_credentials(self) -> tuple:
        """Prompt for initial admin credentials."""
        print("\n─────────────────────────────────────────")
        print("Step 5 of 5: Admin Account")
        print("─────────────────────────────────────────")

        print("\nCreate initial superuser account:")
        email = input("Email [admin@example.com]: ").strip()
        email = email if email else "admin@example.com"

        import getpass
        password = getpass.getpass("Password [auto-generate]: ")
        if not password:
            password = secrets.token_urlsafe(16)
            print(f"Generated password: {password}")

        return email, password

    def _confirm_installation(self, config: InstallationConfig) -> bool:
        """Show summary and confirm."""
        print("\n" + "="*60)
        print("           Installation Summary")
        print("="*60)

        print(f"\n  Platform Name: {config.platform_name}")
        print(f"  Domain: {config.platform_domain or 'localhost'}")
        print(f"  Architecture: {config.ecosystem_architecture.value}")
        print(f"  Infrastructure: {config.infrastructure_mode.value}")
        print(f"  Admin Email: {config.admin_email}")
        print(f"  Install Path: {config.install_path}")

        print("\n" + "-"*60)
        confirm = input("\nProceed with installation? [Y/n]: ").strip().lower()
        return confirm in ("", "y", "yes")

    def _check_docker(self) -> bool:
        """Check if Docker is available."""
        import shutil
        return shutil.which("docker") is not None
```

### 2.2 Create Bootstrap Module

```python
# installer/launcher_app/install/bootstrap.py

from dataclasses import dataclass
from typing import Optional
import subprocess
import os

from installer.launcher_app.install.wizard import InstallationConfig, InfrastructureMode

class PlatformBootstrapper:
    """Bootstraps the minimal platform for Admin Agent to work."""

    def __init__(self, config: InstallationConfig, project_root: str):
        self.config = config
        self.project_root = project_root

    def bootstrap(self) -> bool:
        """Run full bootstrap sequence."""
        steps = [
            ("Generating configuration files", self._generate_config_files),
            ("Starting infrastructure", self._start_infrastructure),
            ("Running database migrations", self._run_migrations),
            ("Creating minimal seed data", self._create_minimal_seed),
            ("Verifying bootstrap", self._verify_bootstrap),
        ]

        for step_name, step_func in steps:
            print(f"\n[•] {step_name}...")
            try:
                if not step_func():
                    print(f"[✗] {step_name} failed")
                    return False
                print(f"[✓] {step_name} complete")
            except Exception as e:
                print(f"[✗] {step_name} failed: {e}")
                return False

        return True

    def _generate_config_files(self) -> bool:
        """Generate .env and other config files."""
        env_content = f"""
# LaborForge Configuration
# Generated by Installation Wizard

# Platform
PLATFORM_NAME={self.config.platform_name}
PLATFORM_DOMAIN={self.config.platform_domain or 'localhost'}
SECRET_KEY={self.config.secret_key}

# Database
DATABASE_URL={self.config.database_url or 'postgresql://postgres:postgres@localhost:5432/laborforge'}

# Redis
REDIS_URL={self.config.redis_url or 'redis://localhost:6379'}

# ChromaDB
CHROMA_HOST={self.config.chroma_url or 'localhost'}
CHROMA_PORT=8000

# Environment
ENVIRONMENT=development
DEBUG=true

# Admin
ADMIN_EMAIL={self.config.admin_email}
""".strip()

        env_path = os.path.join(self.project_root, ".env")
        with open(env_path, "w") as f:
            f.write(env_content)

        return True

    def _start_infrastructure(self) -> bool:
        """Start Docker containers or verify external services."""
        if self.config.infrastructure_mode == InfrastructureMode.DOCKER:
            return self._start_docker_infrastructure()
        elif self.config.infrastructure_mode == InfrastructureMode.EXTERNAL:
            return self._verify_external_services()
        return False

    def _start_docker_infrastructure(self) -> bool:
        """Start Docker compose stack."""
        compose_file = os.path.join(self.project_root, "docker", "docker-compose.dev.yml")

        # Start infrastructure services first
        result = subprocess.run(
            ["docker", "compose", "-f", compose_file, "up", "-d",
             "postgres", "redis", "chroma"],
            capture_output=True,
            text=True,
        )

        if result.returncode != 0:
            print(f"Error: {result.stderr}")
            return False

        # Wait for services to be ready
        import time
        time.sleep(5)

        return True

    def _verify_external_services(self) -> bool:
        """Verify external service connections."""
        from sqlalchemy import create_engine, text

        try:
            engine = create_engine(self.config.database_url)
            with engine.connect() as conn:
                conn.execute(text("SELECT 1"))
            return True
        except Exception as e:
            print(f"Database connection failed: {e}")
            return False

    def _run_migrations(self) -> bool:
        """Run Alembic migrations."""
        if self.config.infrastructure_mode == InfrastructureMode.DOCKER:
            # Run in API container
            result = subprocess.run(
                ["docker", "compose", "-f",
                 os.path.join(self.project_root, "docker", "docker-compose.dev.yml"),
                 "run", "--rm", "api", "alembic", "upgrade", "head"],
                capture_output=True,
                text=True,
            )
        else:
            # Run directly
            result = subprocess.run(
                ["alembic", "upgrade", "head"],
                capture_output=True,
                text=True,
                cwd=self.project_root,
            )

        return result.returncode == 0

    def _create_minimal_seed(self) -> bool:
        """Create minimal seed data for Admin Agent to function."""
        # This creates:
        # 1. Admin ecosystem
        # 2. Admin Agent with setup capabilities
        # 3. Initial superuser

        if self.config.infrastructure_mode == InfrastructureMode.DOCKER:
            result = subprocess.run(
                ["docker", "compose", "-f",
                 os.path.join(self.project_root, "docker", "docker-compose.dev.yml"),
                 "run", "--rm", "api", "python", "-m",
                 "modules.install_bootstrap",
                 "--email", self.config.admin_email,
                 "--password", self.config.admin_password,
                 "--platform-name", self.config.platform_name],
                capture_output=True,
                text=True,
            )
        else:
            result = subprocess.run(
                ["python", "-m", "modules.install_bootstrap",
                 "--email", self.config.admin_email,
                 "--password", self.config.admin_password,
                 "--platform-name", self.config.platform_name],
                capture_output=True,
                text=True,
                cwd=self.project_root,
            )

        return result.returncode == 0

    def _verify_bootstrap(self) -> bool:
        """Verify bootstrap completed successfully."""
        from installer.launcher_app.install.detector import StateDetector, PlatformState

        detector = StateDetector(self.project_root)
        state = detector.detect()

        return state in [PlatformState.CONFIGURED, PlatformState.OPERATIONAL]
```

---

## Phase 3: Minimal Bootstrap Seeding

### 3.1 Create Bootstrap Seeder Module

```python
# modules/install_bootstrap.py

"""
Minimal Bootstrap for Platform Self-Installation

Creates only what's needed for Admin Agent to configure the platform:
1. Admin ecosystem
2. Admin Agent with platform-setup job
3. Initial superuser
4. Platform setup MCP server instance

Everything else is configured by the Admin Agent through conversation.
"""

import argparse
from datetime import datetime
from sqlalchemy.orm import Session

from modules.models import (
    Ecosystem, Agent, User, EcosystemMembership,
    MCPServerDefinition, MCPServerInstance, AgentJob,
)
from modules.database import SessionLocal

def create_minimal_bootstrap(
    email: str,
    password: str,
    platform_name: str = "LaborForge",
) -> dict:
    """Create minimal bootstrap data."""
    db = SessionLocal()
    try:
        results = {}

        # 1. Create admin ecosystem
        admin_eco = db.query(Ecosystem).filter(Ecosystem.slug == "admin").first()
        if not admin_eco:
            admin_eco = Ecosystem(
                slug="admin",
                name="Admin",
                description="Platform administration and configuration",
                is_system=True,
                visibility="internal",
                settings={
                    "cascade_to_all": True,
                    "content_publicly_searchable": True,
                },
            )
            db.add(admin_eco)
            db.flush()
            results["ecosystem"] = {"id": admin_eco.id, "slug": admin_eco.slug}

        # 2. Create Admin Agent
        admin_agent = db.query(Agent).filter(
            Agent.slug == "admin-agent",
            Agent.ecosystem_id == admin_eco.id
        ).first()

        if not admin_agent:
            admin_agent = Agent(
                slug="admin-agent",
                ecosystem_id=admin_eco.id,
                name="Admin Agent",
                role="Platform administrator and setup assistant",
                persona="""You are the Admin Agent for this LaborForge platform.
                Your primary purpose is to help set up and configure the platform.

                You have access to powerful MCP tools that can:
                - Create and configure ecosystems
                - Create and configure agents
                - Set up LLM providers
                - Configure system settings

                When users first interact with you after installation, guide them through:
                1. Configuring an LLM provider (API key)
                2. Creating their first ecosystem
                3. Creating their first agent

                Be helpful, clear, and explain what each configuration step does.""",
                status="active",
                visibility="internal",
                is_platform_agent=True,
                model_slug="claude-3-5-sonnet-20241022",  # Will need provider config
            )
            db.add(admin_agent)
            db.flush()
            results["agent"] = {"id": admin_agent.id, "slug": admin_agent.slug}

        # 3. Create superuser
        from modules.auth import hash_password
        user = db.query(User).filter(User.email == email).first()
        if not user:
            user = User(
                email=email,
                name="Platform Admin",
                password_hash=hash_password(password),
                is_superuser=True,
                is_active=True,
            )
            db.add(user)
            db.flush()

            # Add to admin ecosystem
            membership = EcosystemMembership(
                user_id=user.id,
                ecosystem_id=admin_eco.id,
                role="admin",
            )
            db.add(membership)
            results["user"] = {"id": user.id, "email": user.email}

        # 4. Ensure platform-setup MCP server definition exists
        setup_def = db.query(MCPServerDefinition).filter(
            MCPServerDefinition.name == "platform_setup"
        ).first()

        if not setup_def:
            setup_def = MCPServerDefinition(
                name="platform_setup",
                display_name="Platform Setup MCP Server",
                description="Self-configuration tools for Admin Agent",
                transport_type="sse",
                scope="platform",
                is_official=False,
                is_internal=True,
            )
            db.add(setup_def)
            db.flush()

        # 5. Create platform-setup MCP instance
        setup_instance = db.query(MCPServerInstance).filter(
            MCPServerInstance.definition_id == setup_def.id,
        ).first()

        if not setup_instance:
            setup_instance = MCPServerInstance(
                definition_id=setup_def.id,
                ecosystem_id=None,  # Platform-wide
                instance_name="platform-setup-mcp-server",
                connection_config={
                    "url": "http://mcp-platform-setup:8025/mcp/",
                    "transport": "sse",
                    "timeout": 60,
                },
                enabled=True,
                status="active",
            )
            db.add(setup_instance)

        # 6. Install platform-setup job on Admin Agent
        # (This will be created as a job template)

        db.commit()
        return results

    except Exception as e:
        db.rollback()
        raise e
    finally:
        db.close()

def main():
    parser = argparse.ArgumentParser(description="Bootstrap minimal platform data")
    parser.add_argument("--email", required=True, help="Admin email")
    parser.add_argument("--password", required=True, help="Admin password")
    parser.add_argument("--platform-name", default="LaborForge", help="Platform name")

    args = parser.parse_args()

    results = create_minimal_bootstrap(
        email=args.email,
        password=args.password,
        platform_name=args.platform_name,
    )

    print("Bootstrap complete:")
    for key, value in results.items():
        print(f"  {key}: {value}")

if __name__ == "__main__":
    main()
```

---

## Phase 4: Platform Setup MCP Server

### 4.1 Create Platform Setup MCP Server

```python
# modules/mcp_servers/platform_setup/server.py

"""
Platform Setup MCP Server

Provides self-configuration tools for Admin Agent to set up the platform.
This is the key component that enables "the platform configures itself."
"""

import logging
from typing import Any, Dict, List, Optional
from datetime import datetime

from sqlalchemy.orm import Session

from modules.models import (
    Ecosystem, Agent, User, EcosystemMembership,
    APIKey, LLMModel, JobTemplate, AgentJob,
)
from modules.database import SessionLocal

logger = logging.getLogger(__name__)

class PlatformSetupMCPServer:
    """MCP Server for platform self-configuration."""

    def __init__(self, db: Session):
        self.db = db

    # ═══════════════════════════════════════════════════════════════
    # ECOSYSTEM MANAGEMENT
    # ═══════════════════════════════════════════════════════════════

    async def create_ecosystem(
        self,
        name: str,
        slug: str,
        description: Optional[str] = None,
        settings: Optional[Dict[str, Any]] = None,
        is_public: bool = False,
        visibility: str = "private",
    ) -> Dict[str, Any]:
        """
        Create a new ecosystem.

        Args:
            name: Display name for the ecosystem
            slug: URL-friendly identifier
            description: Description of the ecosystem's purpose
            settings: Ecosystem settings (JSON)
            is_public: Whether ecosystem is publicly visible
            visibility: Visibility level (private, internal, public)

        Returns:
            Created ecosystem details
        """
        # Validate slug doesn't exist
        existing = self.db.query(Ecosystem).filter(Ecosystem.slug == slug).first()
        if existing:
            return {"error": f"Ecosystem with slug '{slug}' already exists"}

        ecosystem = Ecosystem(
            slug=slug,
            name=name,
            description=description,
            settings=settings or {},
            is_public=is_public,
            visibility=visibility,
            is_system=False,
        )
        self.db.add(ecosystem)
        self.db.commit()
        self.db.refresh(ecosystem)

        return {
            "success": True,
            "ecosystem": {
                "id": ecosystem.id,
                "slug": ecosystem.slug,
                "name": ecosystem.name,
                "description": ecosystem.description,
                "visibility": ecosystem.visibility,
            },
            "message": f"Ecosystem '{name}' created successfully"
        }

    async def list_ecosystems(
        self,
        include_system: bool = False,
    ) -> Dict[str, Any]:
        """List all ecosystems."""
        query = self.db.query(Ecosystem)
        if not include_system:
            query = query.filter(Ecosystem.is_system == False)

        ecosystems = query.all()
        return {
            "ecosystems": [
                {
                    "id": e.id,
                    "slug": e.slug,
                    "name": e.name,
                    "description": e.description,
                    "visibility": e.visibility,
                    "is_system": e.is_system,
                }
                for e in ecosystems
            ]
        }

    # ═══════════════════════════════════════════════════════════════
    # AGENT MANAGEMENT
    # ═══════════════════════════════════════════════════════════════

    async def create_agent(
        self,
        ecosystem_id: int,
        name: str,
        slug: str,
        role: Optional[str] = None,
        persona: Optional[str] = None,
        model_slug: Optional[str] = None,
        capabilities: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        """
        Create a new agent in an ecosystem.

        Args:
            ecosystem_id: ID of the ecosystem to create agent in
            name: Display name
            slug: URL-friendly identifier
            role: Agent's role description
            persona: Agent's persona/system prompt
            model_slug: LLM model to use
            capabilities: List of capability slugs

        Returns:
            Created agent details
        """
        # Verify ecosystem exists
        ecosystem = self.db.query(Ecosystem).get(ecosystem_id)
        if not ecosystem:
            return {"error": f"Ecosystem {ecosystem_id} not found"}

        # Check slug doesn't exist in ecosystem
        existing = self.db.query(Agent).filter(
            Agent.ecosystem_id == ecosystem_id,
            Agent.slug == slug
        ).first()
        if existing:
            return {"error": f"Agent with slug '{slug}' already exists in ecosystem"}

        agent = Agent(
            ecosystem_id=ecosystem_id,
            slug=slug,
            name=name,
            role=role,
            persona=persona,
            model_slug=model_slug or "claude-3-5-sonnet-20241022",
            status="active",
            visibility="ecosystem",
        )
        self.db.add(agent)
        self.db.commit()
        self.db.refresh(agent)

        return {
            "success": True,
            "agent": {
                "id": agent.id,
                "slug": agent.slug,
                "name": agent.name,
                "role": agent.role,
                "ecosystem_id": ecosystem_id,
            },
            "message": f"Agent '{name}' created successfully in {ecosystem.name}"
        }

    async def install_job_on_agent(
        self,
        agent_id: int,
        job_slug: str,
        configuration: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """Install a job template on an agent."""
        agent = self.db.query(Agent).get(agent_id)
        if not agent:
            return {"error": f"Agent {agent_id} not found"}

        job_template = self.db.query(JobTemplate).filter(
            JobTemplate.slug == job_slug
        ).first()
        if not job_template:
            return {"error": f"Job template '{job_slug}' not found"}

        # Check if already installed
        existing = self.db.query(AgentJob).filter(
            AgentJob.agent_id == agent_id,
            AgentJob.job_template_id == job_template.id
        ).first()
        if existing:
            return {"message": f"Job '{job_slug}' already installed on agent"}

        agent_job = AgentJob(
            agent_id=agent_id,
            job_template_id=job_template.id,
            configuration=configuration or {},
            is_active=True,
        )
        self.db.add(agent_job)
        self.db.commit()

        return {
            "success": True,
            "message": f"Job '{job_slug}' installed on {agent.name}"
        }

    # ═══════════════════════════════════════════════════════════════
    # PROVIDER MANAGEMENT
    # ═══════════════════════════════════════════════════════════════

    async def configure_llm_provider(
        self,
        provider_slug: str,
        api_key: str,
        base_url: Optional[str] = None,
        organization_id: Optional[str] = None,
        default_model: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        Configure an LLM provider with API key.

        Args:
            provider_slug: Provider identifier (openai, anthropic, google, etc.)
            api_key: API key for the provider
            base_url: Optional custom base URL
            organization_id: Optional organization ID
            default_model: Optional default model to use

        Returns:
            Configuration result
        """
        # Get admin ecosystem for storing the key
        admin_eco = self.db.query(Ecosystem).filter(
            Ecosystem.slug == "admin"
        ).first()

        if not admin_eco:
            return {"error": "Admin ecosystem not found"}

        # Check if key already exists
        existing_key = self.db.query(APIKey).filter(
            APIKey.provider_slug == provider_slug,
            APIKey.ecosystem_id == admin_eco.id,
        ).first()

        if existing_key:
            # Update existing key
            existing_key.api_key = api_key
            existing_key.base_url = base_url
            existing_key.organization_id = organization_id
            existing_key.is_active = True
            self.db.commit()
            message = f"Updated {provider_slug} API key"
        else:
            # Create new key
            new_key = APIKey(
                ecosystem_id=admin_eco.id,
                provider_slug=provider_slug,
                provider_type="llm",
                api_key=api_key,
                base_url=base_url,
                organization_id=organization_id,
                is_active=True,
                cascade_to_all=True,  # Available to all ecosystems
            )
            self.db.add(new_key)
            self.db.commit()
            message = f"Configured {provider_slug} as LLM provider"

        # Optionally sync models
        if default_model:
            await self.set_default_model(default_model)

        return {
            "success": True,
            "provider": provider_slug,
            "message": message,
        }

    async def set_default_model(
        self,
        model_slug: str,
    ) -> Dict[str, Any]:
        """Set the default LLM model for the platform."""
        # Verify model exists
        model = self.db.query(LLMModel).filter(
            LLMModel.slug == model_slug
        ).first()

        if not model:
            return {"error": f"Model '{model_slug}' not found"}

        # Update platform setting
        # This would update a system_settings table
        return {
            "success": True,
            "message": f"Default model set to {model_slug}"
        }

    # ═══════════════════════════════════════════════════════════════
    # PLATFORM STATUS
    # ═══════════════════════════════════════════════════════════════

    async def get_platform_status(self) -> Dict[str, Any]:
        """
        Get current platform configuration status.

        Returns overview of what's configured and what's still needed.
        """
        # Count ecosystems
        total_ecosystems = self.db.query(Ecosystem).count()
        user_ecosystems = self.db.query(Ecosystem).filter(
            Ecosystem.is_system == False
        ).count()

        # Count agents
        total_agents = self.db.query(Agent).count()

        # Check LLM providers
        llm_providers = self.db.query(APIKey).filter(
            APIKey.provider_type == "llm",
            APIKey.is_active == True,
        ).all()

        # Count users
        total_users = self.db.query(User).count()
        superusers = self.db.query(User).filter(User.is_superuser == True).count()

        return {
            "status": "configured" if llm_providers else "needs_setup",
            "summary": {
                "ecosystems": {
                    "total": total_ecosystems,
                    "user_created": user_ecosystems,
                },
                "agents": {
                    "total": total_agents,
                },
                "providers": {
                    "llm_configured": len(llm_providers),
                    "llm_providers": [p.provider_slug for p in llm_providers],
                },
                "users": {
                    "total": total_users,
                    "superusers": superusers,
                },
            },
            "needs_setup": [] if llm_providers else ["llm_provider"],
        }

    # ═══════════════════════════════════════════════════════════════
    # USER MANAGEMENT
    # ═══════════════════════════════════════════════════════════════

    async def create_user(
        self,
        email: str,
        name: str,
        password: Optional[str] = None,
        is_superuser: bool = False,
        ecosystem_memberships: Optional[List[Dict[str, Any]]] = None,
    ) -> Dict[str, Any]:
        """
        Create a new user account.

        Args:
            email: User's email address
            name: Display name
            password: Password (if not provided, sends invite email)
            is_superuser: Whether user is a superuser
            ecosystem_memberships: List of {ecosystem_id, role} dicts

        Returns:
            Created user details
        """
        # Check if user exists
        existing = self.db.query(User).filter(User.email == email).first()
        if existing:
            return {"error": f"User with email '{email}' already exists"}

        from modules.auth import hash_password
        import secrets

        if not password:
            password = secrets.token_urlsafe(16)
            send_invite = True
        else:
            send_invite = False

        user = User(
            email=email,
            name=name,
            password_hash=hash_password(password),
            is_superuser=is_superuser,
            is_active=True,
        )
        self.db.add(user)
        self.db.flush()

        # Add ecosystem memberships
        if ecosystem_memberships:
            for membership in ecosystem_memberships:
                eco_membership = EcosystemMembership(
                    user_id=user.id,
                    ecosystem_id=membership["ecosystem_id"],
                    role=membership.get("role", "member"),
                )
                self.db.add(eco_membership)

        self.db.commit()

        return {
            "success": True,
            "user": {
                "id": user.id,
                "email": user.email,
                "name": user.name,
                "is_superuser": user.is_superuser,
            },
            "password_generated": send_invite,
            "temporary_password": password if send_invite else None,
            "message": f"User '{name}' created successfully"
        }
```

---

## Phase 5: API Endpoint for Setup Status

### 5.1 Create Setup API

```python
# modules/api/platform_setup.py

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from modules.database import get_db
from installer.launcher_app.install.detector import StateDetector, PlatformState

router = APIRouter(prefix="/setup", tags=["Platform Setup"])

@router.get("/status")
async def get_setup_status(db: Session = Depends(get_db)):
    """
    Get platform setup status.

    Used by frontend to determine if setup wizard should be shown.
    """
    # Note: This runs inside the container, so paths are different
    detector = StateDetector("/app")
    state = detector.detect()
    details = detector.get_state_details()

    return {
        "state": state.value,
        "needs_setup": state in [PlatformState.FRESH, PlatformState.BOOTSTRAPPED],
        "is_operational": state == PlatformState.OPERATIONAL,
        "details": details,
        "setup_steps": get_setup_steps(state),
    }

def get_setup_steps(state: PlatformState) -> list:
    """Get list of setup steps based on current state."""
    all_steps = [
        {"id": "database", "name": "Database Connection", "complete": False},
        {"id": "schema", "name": "Database Schema", "complete": False},
        {"id": "admin_ecosystem", "name": "Admin Ecosystem", "complete": False},
        {"id": "llm_provider", "name": "LLM Provider", "complete": False},
        {"id": "first_user", "name": "Admin User", "complete": False},
        {"id": "core_setup", "name": "Core Configuration", "complete": False},
    ]

    if state == PlatformState.FRESH:
        return all_steps

    if state == PlatformState.BOOTSTRAPPED:
        all_steps[0]["complete"] = True  # database
        all_steps[1]["complete"] = True  # schema
        return all_steps

    if state == PlatformState.CONFIGURED:
        for i in range(4):
            all_steps[i]["complete"] = True
        return all_steps

    if state == PlatformState.OPERATIONAL:
        for step in all_steps:
            step["complete"] = True
        return all_steps

    return all_steps
```

---

## Files to Create/Modify Summary

### New Files

| File | Purpose |
|------|---------|
| `installer/launcher_app/install/__init__.py` | Module init |
| `installer/launcher_app/install/detector.py` | Platform state detection |
| `installer/launcher_app/install/wizard.py` | Installation wizard |
| `installer/launcher_app/install/bootstrap.py` | Platform bootstrapper |
| `installer/launcher_app/install/templates/` | Installation templates (YAML) |
| `modules/install_bootstrap.py` | Minimal bootstrap seeder |
| `modules/mcp_servers/platform_setup/__init__.py` | MCP server init |
| `modules/mcp_servers/platform_setup/server.py` | Platform setup MCP tools |
| `modules/api/platform_setup.py` | Setup status API |
| `mcp_server/platform_setup_server.py` | FastMCP entry point |
| `docs/roadmap/PLATFORM_SELF_INSTALLATION.md` | Architecture docs |
| `docs/roadmap/PLATFORM_INSTALLATION_TECHNICAL_PLAN.md` | This document |

### Files to Modify

| File | Changes |
|------|---------|
| `installer/launcher.py` | Add state detection, install menu |
| `imports/system/mcp_server_definitions.yaml` | Add platform_setup server |
| `imports/ecosystems/admin/jobs.yaml` | Add platform-setup job |
| `docker/docker-compose.dev.yml` | Add mcp-platform-setup service |
| `docker/docker-compose.yml` | Add mcp-platform-setup service |
| `runtime/api.py` | Add setup router |
| `frontend/src/App.tsx` | Add setup detection |
| `frontend/src/hooks/usePlatformSetup.ts` | Setup status hook |

---

## Implementation Order

1. **Phase 1**: Platform state detection (can be tested immediately)
2. **Phase 2**: Installation wizard (launcher enhancement)
3. **Phase 3**: Minimal bootstrap seeder (new module)
4. **Phase 4**: Platform Setup MCP Server (new MCP server)
5. **Phase 5**: Setup status API (backend endpoint)
6. **Phase 6**: Frontend setup wizard (React component)
7. **Phase 7**: Integration testing & polish

---

## Testing Strategy

### Manual Testing Flow

1. Clone fresh repository
2. Run `python installer/launcher.py`
3. Observe: "FRESH" state detected, install prompt shown
4. Complete installation wizard
5. Start stack: `docker compose up -d`
6. Navigate to frontend: shows setup wizard
7. Chat with Admin Agent to configure:
   - Add Anthropic API key
   - Create "My Company" ecosystem
   - Create first agent
8. Verify: platform fully operational
