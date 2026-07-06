# Testing System Architecture

**Last Updated**: November 1, 2025  
**Purpose**: Explain how the testing system connects and how to use it

---

## System Architecture

```
┌─────────────────────────────────────────────────────────────┐
│                    USER INTERFACES                           │
├─────────────────────────────────────────────────────────────┤
│                                                               │
│  1. Interactive Launcher (launcher.py)                       │
│     └─> Menu Option 5: "Run System Tests"                   │
│         └─> 15 different test options                       │
│                                                               │
│  2. CLI Commands (NOT YET INSTALLED)                         │
│     └─> `laborforge test` (requires poetry install)         │
│     └─> `laborforge-launcher` (interactive menu)            │
│                                                               │
│  3. Web UI                                                    │
│     └─> http://localhost:8080/admin/settings/tests          │
│         └─> Test Suites tab                                  │
│         └─> Test Execution History                          │
│                                                               │
└─────────────────────────────────────────────────────────────┘
                              │
                              ▼
┌─────────────────────────────────────────────────────────────┐
│                    BACKEND API                               │
├─────────────────────────────────────────────────────────────┤
│                                                               │
│  FastAPI Endpoints (modules/api/tests.py)                   │
│  ├─> POST /api/tests/execute                                │
│  ├─> GET  /api/tests/suites                                 │
│  ├─> GET  /api/tests/executions                             │
│  ├─> GET  /api/tests/suites/{id}/prerequisites              │
│  └─> POST /api/tests/execute/batch (PLANNED)                │
│                                                               │
└─────────────────────────────────────────────────────────────┘
                              │
                              ▼
┌─────────────────────────────────────────────────────────────┐
│                   TEST ENGINE                                │
├─────────────────────────────────────────────────────────────┤
│                                                               │
│  Test Execution Engine (modules/test_engine.py)             │
│  ├─> execute_test_suite()                                   │
│  ├─> LangGraph workflow execution                           │
│  ├─> System health checks                                   │
│  ├─> Agent capability tests                                 │
│  └─> Integration tests                                      │
│                                                               │
└─────────────────────────────────────────────────────────────┘
                              │
                              ▼
┌─────────────────────────────────────────────────────────────┐
│                    DATABASE                                  │
├─────────────────────────────────────────────────────────────┤
│                                                               │
│  PostgreSQL Tables:                                          │
│  ├─> test_suites (8 seeded)                                 │
│  ├─> test_executions (history)                              │
│  ├─> batch_executions (NEW - for batch runs)                │
│  ├─> test_prompts (test instructions)                       │
│  └─> test_variables (test parameters)                       │
│                                                               │
└─────────────────────────────────────────────────────────────┘
```

---

## How to Run Tests

### Method 1: Interactive Launcher (CURRENT - WORKS NOW)

**Start the launcher**:
```bash
python installer/launcher.py
```

**Navigate to tests**:
1. Select option `5` - "Run System Tests"
2. Choose from 15 test options:
   - Quick Health Check
   - Enhanced Health Check
   - System Stress Test
   - Comprehensive Test Suite
   - Specific Test Categories
   - Chat/Agent Live Testing
   - View Test Results
   - etc.

**Example**:
```
LABORFORGE INSTALLER LAUNCHER
Available Operations:
1. Optimized Reset (Recommended)
2. Install System
3. Seed Database
4. Run Database Migrations
5. Run System Tests          <-- SELECT THIS
6. Check System Status
...

Enter your choice (1-15): 5

--- RUN SYSTEM TESTS ---
Testing Options:
1. Quick Health Check (Fast)
2. Enhanced Health Check (Comprehensive)
...
```

---

### Method 2: CLI Commands (REQUIRES SETUP)

**First, install the CLI commands**:
```bash
# In the project root
poetry install

# This creates the `laborforge` command
```

**Then use the CLI**:
```bash
# List all tests
laborforge test --list

# Run specific test
laborforge test --suite "System Health Check"

# Run by category
laborforge test --category system

# Run with verbose output
laborforge test --verbose

# Open interactive launcher
laborforge-launcher
```

**Why it's not working yet**:
- The CLI commands are defined in `pyproject.toml` but not installed
- You need to run `poetry install` to create the commands
- Alternatively, run directly: `python installer/cli/main.py test --list`

---

### Method 3: Web UI (WORKS NOW)

**Access the UI**:
1. Start the application (if not running):
   ```bash
   python installer/launcher.py
   # Select "1. Optimized Reset" or "2. Install System"
   ```

2. Open browser: `http://localhost:8080/admin/settings/tests`

3. Navigate to "Test Suites" tab

4. Click "Run" button next to any test

5. View results in "Execution History"

---

## Current Test Suites (Seeded)

### System Tests (2)
1. **System Health Check**
   - Category: system
   - Type: functional
   - Tests: Database connectivity, system health, agent availability

2. **System Performance Baseline**
   - Category: system
   - Type: functional
   - Tests: Performance metrics, baseline establishment

### Ecosystem Tests (3)
3. **Ecosystem Configuration Validation**
   - Category: ecosystem
   - Type: functional
   - Tests: Ecosystem settings, configuration validity

4. **Ecosystem Tool Integration**
   - Category: ecosystem
   - Type: integration
   - Tests: Tool availability, integration points

### Agent Tests (2)
5. **Agent Capability Validation**
   - Category: agent
   - Type: functional
   - Tests: Agent capabilities, tool access

6. **Agent Interaction Testing**
   - Category: agent
   - Type: integration
   - Tests: Agent-to-agent communication, agent-to-user interaction

### E2E Tests (1)
7. **End-to-End Workflow Testing**
   - Category: e2e
   - Type: integration
   - Tests: Complete workflows from start to finish

8. **API Integration Testing**
   - Category: integration
   - Type: integration
   - Tests: API endpoints, integration points

---

## What's Connected to What

### Launcher → CLI Commands
- `installer/launcher.py` - Interactive menu (Option 5)
- `installer/cli/main.py` - Typer CLI app
- `installer/cli/commands.py` - Individual commands including `test()`

**Connection**: Both use the same backend API endpoints

### CLI → Backend API
- CLI makes HTTP requests to `http://localhost:8000/api/tests/*`
- Requires API to be running
- Uses `requests` library

### Web UI → Backend API
- Frontend makes fetch/axios requests to API
- Real-time updates via polling (WebSocket planned)
- React components in `frontend/src/components/settings/TestsTab.tsx`

### Backend API → Test Engine
- API endpoints call `test_engine.execute_test_suite()`
- Test engine runs LangGraph workflows
- Results stored in database

### Test Engine → Database
- Reads test suites from `test_suites` table
- Creates execution records in `test_executions` table
- Stores results, logs, and errors

---

## Installation Status

### ✅ What Works Now (No Setup Required)
1. **Interactive Launcher** - `python installer/launcher.py`
2. **Web UI** - `http://localhost:8080/admin/settings/tests`
3. **Backend API** - All endpoints functional
4. **Test Engine** - Executes tests successfully
5. **Database** - 8 test suites seeded

### 🔧 What Requires Setup
1. **CLI Commands** - Need `poetry install` to create `laborforge` command
2. **Batch Execution** - API endpoints planned but not implemented
3. **Real-time Updates** - WebSocket support planned
4. **Test Queue** - Frontend component planned
5. **Enhanced Results Viewer** - Frontend component planned

---

## How to Install CLI Commands

### Option 1: Poetry Install (Recommended)
```bash
# In project root
poetry install

# Verify installation
laborforge --help
laborforge test --list
```

### Option 2: Direct Python Execution
```bash
# Run CLI directly without installing
python installer/cli/main.py --help
python installer/cli/main.py test --list

# Run launcher directly
python installer/launcher.py
```

### Option 3: Add to PATH (Advanced)
```bash
# Create a shell script/batch file
# Windows (create laborforge.bat):
@echo off
python %~dp0installer\cli\main.py %*

# Linux/Mac (create laborforge.sh):
#!/bin/bash
python "$(dirname "$0")/installer/cli/main.py" "$@"
```

---

## Troubleshooting

### "laborforge: command not found"
**Cause**: CLI commands not installed  
**Fix**: Run `poetry install` or use `python installer/cli/main.py`

### "Cannot connect to API"
**Cause**: Application not running  
**Fix**: Start the application first:
```bash
python installer/launcher.py
# Select "1. Optimized Reset" or "2. Install System"
```

### "No test suites found"
**Cause**: Database not seeded  
**Fix**: Run a reset:
```bash
python installer/launcher.py
# Select "1. Optimized Reset"
```

### "Test execution failed"
**Cause**: Missing prerequisites (agents, API keys, etc.)  
**Fix**: Check prerequisites in Web UI or run:
```bash
python installer/cli/main.py test --list
# Look for prerequisite warnings
```

---

## Next Steps

### For Users
1. Use `python installer/launcher.py` for now (works immediately)
2. Run `poetry install` to enable `laborforge` command
3. Access Web UI for visual test management

### For Developers
1. Complete batch execution API implementation
2. Create frontend test queue component
3. Add WebSocket support for real-time updates
4. Implement enhanced results viewer

---

## Summary

**Current State**:
- ✅ Tests work via launcher (Option 5)
- ✅ Tests work via Web UI
- ✅ Backend API fully functional
- 🔧 CLI commands require `poetry install`
- 📋 Batch execution planned but not implemented

**How to Use Right Now**:
```bash
# Easiest way (works immediately):
python installer/launcher.py
# Select Option 5: Run System Tests

# Or use Web UI:
# http://localhost:8080/admin/settings/tests
```

**After `poetry install`**:
```bash
laborforge test --list
laborforge test --category system
laborforge-launcher  # Opens interactive menu
```

---

**End of Architecture Document**

