# LaborForge Launcher Documentation

## Overview

The LaborForge Launcher is a comprehensive control center and operations management interface for the LaborForge platform. It serves as the primary interface for system administrators, developers, and operators to manage all aspects of the LaborForge installation.

## What is the Launcher?

The launcher is a Python-based interactive application that provides:

- **System Installation & Setup**: Initial installation and configuration
- **Lifecycle Management**: Start, stop, restart, and monitor services
- **Operational Control**: Health monitoring, troubleshooting, and maintenance
- **Configuration Management**: Settings, profiles, and environment management
- **Development Tools**: Testing, debugging, and development workflow support

## Documentation Structure

### Core Documentation
- [**Installation Guide**](installation.md) - How to install and set up the launcher
- [**User Guide**](user-guide.md) - How to use the launcher's features
- [**Configuration Reference**](configuration.md) - Configuration options and settings

### Feature Documentation
- [**Lifecycle Management**](features/lifecycle-management.md) - Service control and health monitoring
- [**Operational Features**](features/operational-features.md) - Troubleshooting and maintenance tools
- [**Development Tools**](features/development-tools.md) - Development workflow and testing features
- [**Monitoring & Analytics**](features/monitoring-analytics.md) - System insights and performance tracking

### Advanced Topics
- [**Architecture Overview**](architecture.md) - How the launcher is structured
- [**Extension Development**](extensions.md) - How to add new features
- [**Troubleshooting**](troubleshooting.md) - Common issues and solutions
- [**API Reference**](api-reference.md) - Programmatic access to launcher functions

### Roadmaps & Planning
- [**Feature Roadmap**](roadmaps/feature-roadmap.md) - Planned features and timeline
- [**Architecture Roadmap**](roadmaps/architecture-roadmap.md) - Technical evolution plans
- [**Integration Roadmap**](roadmaps/integration-roadmap.md) - Third-party tool integration plans

## Quick Start

### Basic Usage
```bash
# Navigate to project directory
cd /path/to/laborforge

# Launch the launcher
python installer/launcher.py
```

### Common Operations
1. **Docker Management**: Choose option 1
2. **Dev Reset (Limited Docs)**: Choose option 2
3. **Full Reset**: Choose option 3
4. **Seed Database**: Choose option 4

## Key Features

### System Management
- One-click installation and reset
- Automated dependency management
- Environment validation and setup

### Lifecycle Control
- Service start/stop/restart
- Health monitoring and alerts
- Performance optimization

### Operational Tools
- Troubleshooting diagnostics
- Backup (create only; restore is not exposed in launcher)
- Configuration management

### Monitoring & Insights
- Real-time system status
- Performance metrics
- Resource utilization tracking

## Architecture

The launcher is built with a modular architecture:

- **Core Launcher**: Main interactive interface
- **Feature Modules**: Specialized functionality for different areas
- **Integration Layer**: Connects to LaborForge services and external tools
- **Configuration System**: Manages settings and profiles

## Development Status

The launcher is currently in active development with:

- Core Installation: Available
- Reset + Seed workflows: Available
- Docker Management: Available
- Cloud Operations: Available when enabled (see below)

## Cloud Operations

The launcher can manage remote dev instances via an Ops API when configured.

### Launcher-side configuration

- Create `config/cloud_ops.yaml` from `config/cloud_ops_template.yaml` (local-only; gitignored)
- Or set:
  - `LABORFORGE_CLOUD_OPS_BASE_URL`
  - `LABORFORGE_CLOUD_OPS_API_KEY`

### Server-side configuration (cloud instance)

The API exposes `/api/ops/*` but requests will only succeed when enabled:

- `CLOUD_OPS_ENABLE=true`
- `LABORFORGE_CLOUD_OPS_API_KEY=...` (must match launcher `config/cloud_ops.yaml`)

Destructive ops (reset/seed) require:

- `CLOUD_OPS_ENABLE_DESTRUCTIVE=true`

Git deploy requires:

- `CLOUD_OPS_ENABLE_GIT_DEPLOY=true`
- `CLOUD_OPS_TARGET_TYPE=runner_sidecar`
- `CLOUD_OPS_RUNNER_SHARED_SECRET=...` (must match runner key)
- `ops-runner` service running in the VM compose stack

CI/CD triggers require:

- `CLOUD_OPS_ENABLE_CICD=true`
- `CLOUD_OPS_CICD_PROVIDER=github_actions` (default)
- `OPS_GITHUB_OWNER`, `OPS_GITHUB_REPO`, `OPS_GITHUB_WORKFLOW_ID`, `OPS_GITHUB_TOKEN`

## Contributing

To contribute to the launcher:

1. Review the [Architecture Overview](architecture.md)
2. Check the [Feature Roadmap](roadmaps/feature-roadmap.md)
3. Follow the [Development Guidelines](../../development/README.md)
4. Submit pull requests for new features or improvements

## Support

For launcher-specific issues:

1. Check the [Troubleshooting Guide](troubleshooting.md)
2. Review the [Common Issues](troubleshooting.md#common-issues) section
3. Check the [GitHub Issues](https://github.com/your-repo/laborforge/issues) page
4. Create a new issue with detailed information about your problem

## Related Documentation

- [**Installer Documentation**](../installer/README.md) - Core installer functionality
- [**Architecture Overview**](../../architecture/README.md) - Overall system architecture
- [**Development Guidelines**](../../development/README.md) - Development standards and practices
- [**API Documentation**](../../api/README.md) - LaborForge API reference 