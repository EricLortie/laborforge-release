# LaborForge Installer

A professional, configurable installer wrapper for the LaborForge platform.

## Features

- **Interactive Installation**: Beautiful terminal interface with progress bars and status indicators
- **Configuration Profiles**: Pre-defined installation profiles (Development, Production, Minimal, Testing)
- **Environment Validation**: Comprehensive system checks before installation
- **Backup & Rollback**: Automatic backup creation and rollback capabilities
- **Comprehensive Logging**: File-based logging with console output and rotation
- **Docker Integration**: Full Docker container management and optimization
- **System Reset**: Complete environment reset using the new modular reset system

## Quick Start

### Option 1: Interactive Launcher (Recommended for New Users)

The easiest way to use the installer is through the interactive launcher:

```bash
# Start the interactive launcher
python installer/launcher.py

# Or use the simple entry point
python installer/run.py

# Windows users can double-click
installer/launch.bat

# Unix/Linux/Mac users can run
./installer/launch.sh
```

The launcher provides a simple numbered menu:
- **1. Install LaborForge** - Fresh installation with profile selection
- **2. Reset/Reinstall System** - Complete system reset and reinstall
- **3. Seed/Update Data** - Update database with fresh data
- **4. Run System Tests** - Validate system health and functionality
- **5. System Status** - Check current system status
- **6. Configuration Management** - Manage installer settings
- **7. Backup Management** - Create and manage backups
- **8. View Logs** - Access system logs
- **9. Exit** - Close the launcher

### Install Dependencies

First, install the required dependencies:

```bash
poetry install
```

### Run the Installer

#### Option 2: As a Python module
```bash
python -m installer --help
```

#### Option 3: Direct CLI script
```bash
python installer/cli.py --help
```

#### Option 4: Interactive installation
```bash
python -m installer install
```

## Usage Examples

### Basic Installation
```bash
# Interactive installation with profile selection
python -m installer install

# Install with specific profile
python -m installer install --profile production

# Install with custom options
python -m installer install --test-data --vector-deps --verbose
```

### Configuration Management
```bash
# Show current configuration
python -m installer config show

# Validate configuration
python -m installer config validate

# Reset to defaults
python -m installer config reset
```

### Profile Management
```bash
# List available profiles
python -m installer profiles list

# Create new profile
python -m installer profiles create

# Edit existing profile
python -m installer profiles edit development
```

### System Operations
```bash
# Check system status
python -m installer status

# Validate environment
python -m installer validate

# Reset the LaborForge environment
python -m installer reset

# Reset with specific options
python -m installer reset --no-interactive --light-mode --backend-only

# View logs
python -m installer logs --level INFO --tail 50
```

### Reset Command
```bash
# Basic reset (interactive)
python -m installer reset

# Non-interactive reset with light mode
python -m installer reset --no-interactive --light-mode

# Reset with test data and vector dependencies
python -m installer reset --test-data --vector-deps

# Backend-only reset
python -m installer reset --backend-only

# Reset with Docker cleanup
python -m installer reset --docker-cleanup --verbose

# Skip slow operations for faster reset
python -m installer reset --no-slowdowns --skip-csv-validation
```

**Reset Command Options:**
- `--profile, -p`: Reset profile to use
- `--interactive/--no-interactive`: Enable/disable interactive mode (default: interactive)
- `--test-data`: Include test data in reset
- `--vector-deps`: Include vector database dependencies
- `--light-mode/--heavy-mode`: Use light mode for faster reset (default: light)
- `--backend-only`: Reset only backend services
- `--verbose`: Enable verbose output
- `--docker-cleanup`: Perform Docker cleanup operations
- `--no-slowdowns`: Skip operations that slow down the process
- `--skip-csv-validation`: Skip CSV validation for faster reset
- `--skip-docker-env-log`: Skip detailed Docker environment logging
- `--health-check-timeout`: Health check timeout in seconds (default: 120)
- `--health-check-interval`: Health check interval in seconds (default: 1.0)

**Reset Process:**
The reset command uses the new modular reset system to completely reset your LaborForge environment:
1. **Phase 1**: Shutdown all services
2. **Phase 2**: Cleanup containers, volumes, and data
3. **Phase 3**: Startup core services
4. **Phase 4**: Database initialization and migration
5. **Phase 5**: Data seeding (optional)
6. **Phase 6**: Final verification and status report

### Backup Management
```bash
# Create backup
python -m installer backup create

# List backups
python -m installer backup list

# Restore from backup
python -m installer backup restore backup_name
```

## Installation Profiles

### Development Profile
- Full development environment
- Test data included
- Verbose logging enabled
- Light mode for faster setup

### Production Profile
- Production-ready environment
- No test data
- Performance optimization enabled
- Docker cleanup enabled

### Minimal Profile
- Backend services only
- No test data
- Light mode
- Fastest installation

### Testing Profile
- Optimized for CI/CD
- Test data included
- Performance optimization
- Docker cleanup enabled

## Configuration

The installer uses YAML configuration files. Default configuration is located at:
- `installer/config/default.yaml` - Default settings and profiles
- `~/.laborforge/installer.yaml` - User-specific configuration

### Key Configuration Sections

- **Profiles**: Installation profile definitions
- **Logging**: Log level, file paths, rotation settings
- **Docker**: Cleanup policies, image optimization
- **Backup**: Backup settings and retention policies
- **Validation**: Environment validation rules

## Development

### Project Structure
```
installer/
├── __init__.py              # Package initialization
├── __main__.py              # Module entry point
├── cli.py                   # Direct CLI script
├── core/                    # Core installer logic
│   ├── installer.py         # Main installer class
│   ├── config.py            # Configuration management
│   └── validators.py        # Environment validation
├── cli/                     # CLI interface
│   ├── main.py              # Main CLI entry point
│   └── commands.py          # Command implementations
├── logging/                  # Logging system
│   ├── handlers.py          # Custom log handlers
│   └── formatters.py        # Log formatters
└── config/                   # Configuration files
    └── default.yaml         # Default configuration
```

### Testing
Run the test script to verify the installer works:
```bash
python test_installer.py
```

### Adding New Commands
1. Add command function to `installer/cli/commands.py`
2. Register command in `installer/cli/main.py`
3. Update help text and documentation

## Troubleshooting

### Common Issues

1. **Import Errors**: Ensure all dependencies are installed with `poetry install`
2. **Configuration Errors**: Check that configuration files are valid YAML
3. **Permission Errors**: Ensure you have write access to log and backup directories

### Getting Help

- Run `python -m installer --help` for command overview
- Check logs with `python -m installer logs`
- Validate environment with `python -m installer validate`

## License

This installer is part of the LaborForge platform and follows the same licensing terms. 