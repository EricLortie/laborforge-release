# LaborForge Docker Management Scripts

This directory contains batch files for managing LaborForge Docker containers and services through the installer launcher.

## Available Scripts

### Development Environment
- `lf-dev-up.bat` - Start development environment with all services
- `lf-dev-down.bat` - Stop development environment
- `lf-dev-restart.bat` - Restart development environment (stop + start)

### Production Environment
- `lf-prod-up.bat` - Start production environment
- `lf-prod-down.bat` - Stop production environment

### Monitoring & Maintenance
- `lf-status.bat` - Show container status and network information
- `lf-logs.bat` - Interactive log viewer for different services
- `lf-clean.bat` - Clean up unused Docker resources
- `lf-clean-force.bat` - Force cleanup for stubborn containers and networks

### Building Containers
- `lf-build-all.bat` - Build all development containers with cache
- `lf-build-all-no-cache.bat` - Build all development containers without cache
- `lf-build-specific.bat` - Build a specific container with cache option
- `lf-build-production.bat` - Build production containers with cache option

## Usage

### Through the Installer Launcher (Recommended)
1. Run `python installer/launcher.py`
2. Select option **10. Docker Management**
3. Choose the desired operation from the submenu

### Build Options
When you select **9. Build Containers**, you'll have these options:
- Build All (with cache): Fastest option, reuses existing layers
- Build All (no cache): Slower but ensures completely fresh builds
- Build Specific: Choose individual containers to rebuild
- Build Production: Build production environment containers

### Direct Execution
You can also run these scripts directly from the `docker` directory:
```cmd
cd C:\Dev\Code\laborforge\docker
lf-dev-up.bat
```

## Service Ports

When running, the following services will be available:

### Development Environment
- Frontend: http://localhost:3000
- API: http://localhost:8000
- Nginx: http://localhost:8080
- PostgreSQL: localhost:5433
- Redis: localhost:6380
- Chroma: localhost:8001
- Voice Sidecar: internal (no host port), health at http://voice:8088/health inside network

### Production Environment
- Frontend: http://localhost:3000
- API: http://localhost:8000
- Nginx: http://localhost:8080
- PostgreSQL: localhost:5433
- Redis: localhost:6380

## Requirements

- Docker Desktop running
- Docker Compose installed
- Sufficient system resources (at least 4GB RAM, 2GB free disk space)

## Troubleshooting

### Common Issues
1. Port conflicts: Ensure ports 3000, 8000, 8080, 5433, 6380, 8001 are available
2. Docker not running: Start Docker Desktop before running scripts
3. Permission errors: Run as administrator if needed
4. Container stuck: Use `lf-clean.bat` to reset everything

### Getting Help
- Check container status with `lf-status.bat`
- View logs with `lf-logs.bat`
- Use the main installer launcher for comprehensive troubleshooting

## File Locations

- Scripts: `installer/docker/`
- Docker Compose: `docker/docker-compose.dev.yml` (dev), `docker/docker-compose.yml` (prod)
- Project Root: `C:\Dev\Code\laborforge\` 