# LaborForge Testing System - User Guide

**Last Updated**: November 1, 2025  
**Version**: 1.0  
**For**: LaborForge v0.9.x

---

## 📖 Table of Contents

1. [Quick Start](#quick-start)
2. [Testing Menu Overview](#testing-menu-overview)
3. [Infrastructure Tests](#infrastructure-tests)
4. [Application Tests](#application-tests)
5. [Interactive & Analysis](#interactive--analysis)
6. [Troubleshooting](#troubleshooting)
7. [FAQ](#faq)

---

## 🚀 Quick Start

### Step 1: Start the Launcher

```bash
cd C:\Dev\Code\laborforge
python installer/launcher.py
```

### Step 2: Navigate to Tests

From the main menu, select:
```
5. Run System Tests
```

### Step 3: Choose Your Test Type

The testing menu is organized into three sections:
- **Infrastructure Tests** (1-7) - System health & performance
- **Application Tests** (8-13) - Agents, ecosystems, workflows
- **Interactive & Analysis** (14-16) - Live testing & discovery

---

## 📋 Testing Menu Overview

```
======================================================================
                    LABORFORGE TESTING SYSTEM
======================================================================

----------------------------------------------------------------------
INFRASTRUCTURE TESTS (System Health & Performance)
----------------------------------------------------------------------
1. Quick Health Check (Fast - ~10s)
2. Enhanced Health Check (Comprehensive - ~30s)
3. System Stress Test (Load Testing - ~5-10min)
4. System Benchmark (Performance Metrics - ~2-5min)
5. System Diagnostic (Issue Detection - ~1-2min)
6. Database Health Analysis
7. Nginx Health Check Diagnostic

----------------------------------------------------------------------
APPLICATION TESTS (Agents, Ecosystems, Workflows)
----------------------------------------------------------------------
8. Run All Application Tests (Comprehensive)
9. Run Tests by Category (System/Ecosystem/Agent/E2E)
10. Run Specific Test Suite
11. List All Available Test Suites
12. View Test Execution History
13. View Detailed Test Results

----------------------------------------------------------------------
INTERACTIVE & ANALYSIS
----------------------------------------------------------------------
14. Chat/Agent Live Testing (Interactive)
15. View Failed Test Files (Legacy)
16. Show Test Discovery Info (All Tests)

----------------------------------------------------------------------
17. Back to Main Menu
----------------------------------------------------------------------
```

---

## 🏗️ Infrastructure Tests

These tests verify that Docker, databases, and services are working correctly.

### 1. Quick Health Check (Fast - ~10s)

**What it does**:
- Checks if installer module works
- Verifies Docker is available
- Tests if test infrastructure exists
- Checks Docker container status

**When to use**:
- After starting the application
- Before running other tests
- Quick sanity check

**Example output**:
```
--- QUICK HEALTH CHECK ---
Running basic system health checks...
1. Testing installer module availability...
   PASS: Installer module: PASSED
2. Testing Docker availability...
   PASS: Docker: PASSED
3. Testing test infrastructure availability...
   PASS: Test runner script: PASSED
4. Testing test suite availability...
   PASS: Test suite: PASSED
```

### 2. Enhanced Health Check (Comprehensive - ~30s)

**What it does**:
- Everything from Quick Health Check
- Plus: Database connectivity
- Plus: API responsiveness
- Plus: Container health details

**When to use**:
- After a reset
- When troubleshooting issues
- Before deploying changes

### 3. System Stress Test (Load Testing - ~5-10min)

**What it does**:
- Runs heavy load on the system
- Tests multiple concurrent requests
- Checks memory/CPU under load

**When to use**:
- Before production deployment
- Performance testing
- Capacity planning

**Warning**: This test is resource-intensive!

### 4. System Benchmark (Performance Metrics - ~2-5min)

**What it does**:
- Measures baseline performance metrics
- API response times
- Database query speeds
- Container startup times

**When to use**:
- Establishing performance baselines
- Comparing before/after changes
- Performance regression testing

### 5. System Diagnostic (Issue Detection - ~1-2min)

**What it does**:
- Comprehensive system analysis
- Checks all services
- Verifies configurations
- Identifies issues

**When to use**:
- Something isn't working
- Troubleshooting errors
- System health audit

### 6. Database Health Analysis

**What it does**:
- Checks database performance
- Analyzes query patterns
- Identifies slow queries
- Verifies table integrity

**When to use**:
- Database performance issues
- After migrations
- Regular maintenance

### 7. Nginx Health Check Diagnostic

**What it does**:
- Tests reverse proxy
- Checks routing
- Verifies SSL/TLS
- Tests upstream connections

**When to use**:
- Frontend not loading
- API connection issues
- SSL/TLS problems

---

## 🤖 Application Tests

These tests verify that agents, ecosystems, and workflows are functioning correctly.

**⚠️ IMPORTANT**: Application tests require the API to be running!

If you see:
```
[X] ERROR: API is not running!
Please start the application first:
  1. Return to main menu
  2. Select '1. Optimized Reset' or '2. Install System'
```

You need to start the application first.

### 8. Run All Application Tests (Comprehensive)

**What it does**:
- Runs all 8 seeded test suites
- Tests system health, performance, ecosystems, agents
- Comprehensive validation

**Test suites included**:
1. System Health Check
2. System Performance Baseline
3. Ecosystem Configuration Validation
4. Ecosystem Tool Integration
5. Agent Capability Validation
6. Agent Interaction Testing
7. End-to-End Workflow Testing
8. API Integration Testing

**Example output**:
```
Running 8 test suite(s)...

⏳ System Health Check... ✅ PASSED (2 tests, 1.2s)
⏳ System Performance Baseline... ✅ PASSED (3 tests, 2.1s)
⏳ Ecosystem Configuration Validation... ✅ PASSED (2 tests, 1.5s)
...

============================================================
Test Summary:
============================================================

Passed:  8
Failed:  0

Total: 8 test suite(s)
```

**When to use**:
- After a reset
- Before deploying changes
- Regular validation
- CI/CD pipelines

**Time**: ~15-30 seconds for all tests

### 9. Run Tests by Category

**What it does**:
- Lets you run only specific categories of tests
- Faster than running all tests

**Categories**:
1. **System Tests** - Infrastructure & Health
   - System Health Check
   - System Performance Baseline

2. **Ecosystem Tests** - Configuration & Tools
   - Ecosystem Configuration Validation
   - Ecosystem Tool Integration

3. **Agent Tests** - Capabilities & Interactions
   - Agent Capability Validation
   - Agent Interaction Testing

4. **Integration Tests** - API & Services
   - API Integration Testing

5. **E2E Tests** - End-to-End Workflows
   - End-to-End Workflow Testing

**When to use**:
- Testing specific functionality
- Faster feedback loop
- Targeted validation

**Example**:
```
Select category (1-6): 1

Running system tests...
----------------------------------------------------------------------
⏳ System Health Check... ✅ PASSED (2 tests, 1.2s)
⏳ System Performance Baseline... ✅ PASSED (3 tests, 2.1s)

Passed:  2
Failed:  0
```

### 10. Run Specific Test Suite

**What it does**:
- Lists all available test suites
- Lets you run one specific suite

**When to use**:
- Testing a specific feature
- Debugging a failing test
- Quick validation

**Example**:
```
Fetching available test suites...

Available Test Suites:

✅ System Health Check (ID: 1)
   Category: system | Type: functional
   Comprehensive system health and connectivity tests

✅ System Performance Baseline (ID: 2)
   Category: system | Type: functional
   Establish and monitor system performance baselines

...

Enter test suite name (or 'cancel' to go back): System Health Check

Running test suite: System Health Check
----------------------------------------------------------------------
⏳ System Health Check... ✅ PASSED (2 tests, 1.2s)
```

### 11. List All Available Test Suites

**What it does**:
- Shows all test suites in the system
- Displays status (active/inactive)
- Shows category and type

**When to use**:
- Discovering available tests
- Planning test strategy
- Documentation

**Example output**:
```
ALL AVAILABLE TEST SUITES

✅ System Health Check (ID: 1)
   Category: system | Type: functional
   Comprehensive system health and connectivity tests

✅ System Performance Baseline (ID: 2)
   Category: system | Type: functional
   Establish and monitor system performance baselines

⏸️ Legacy Test Suite (ID: 9)
   Category: legacy | Type: deprecated
   (Inactive - not run by default)

Total: 8 test suite(s)
```

### 12. View Test Execution History

**What it does**:
- Shows last 25 test executions
- Displays status, duration, pass/fail counts
- Helps track test trends

**When to use**:
- Reviewing recent test runs
- Identifying flaky tests
- Audit trail

**Example output**:
```
TEST EXECUTION HISTORY

Showing last 10 test executions:

----------------------------------------------------------------------
[OK] Suite ID: 1 | Execution: e23f34cd...
    Status: completed | Duration: 1.2s
    Passed: 2 | Failed: 0
----------------------------------------------------------------------
[X] Suite ID: 2 | Execution: 6d45be69...
    Status: failed | Duration: 2.1s
    Passed: 2 | Failed: 1
----------------------------------------------------------------------
```

### 13. View Detailed Test Results

**What it does**:
- Shows detailed results for a specific test execution
- Includes error messages, stack traces
- Individual test breakdowns

**When to use**:
- Debugging test failures
- Understanding what went wrong
- Detailed analysis

**Example**:
```
Enter execution ID (or 'cancel'): e23f34cd

======================================================================
Execution ID: e23f34cd-4e17-48f8-ae2b-e8dec9f57921
Test Suite ID: 1
Status: completed
Duration: 1.23s
======================================================================

Results:
  Passed: 2
  Failed: 0
  Total: 2

Detailed Results:
  [OK] test_system_health (0.50s)
  [OK] test_database_connectivity (0.73s)
```

---

## 🔬 Interactive & Analysis

### 14. Chat/Agent Live Testing (Interactive)

**What it does**:
- Interactive testing with agents
- Send messages, get responses
- Test conversation flows in real-time

**When to use**:
- Manual agent testing
- Conversation flow validation
- Debugging agent behavior

**Example**:
```
--- CHAT/AGENT LIVE TESTING ---

Available agents:
1. Admin Agent
2. Support Agent
3. Creative Agent

Select agent (1-3): 1

You: Hello, can you help me?
Admin Agent: Hello! I'm the Admin Agent. How can I assist you today?

You: What's the system status?
Admin Agent: Let me check the system status for you...
[System status details...]
```

### 15. View Failed Test Files (Legacy)

**What it does**:
- Shows which legacy test files failed
- Error details from pytest runs

**When to use**:
- Debugging legacy tests
- Migration from old system

### 16. Show Test Discovery Info (All Tests)

**What it does**:
- Shows both application and legacy tests
- Complete test inventory
- Useful for understanding the full test landscape

**When to use**:
- Understanding available tests
- Planning test strategy
- Documentation

---

## 🔧 Troubleshooting

### Problem: "API is not running"

**Symptom**:
```
[X] ERROR: API is not running!
```

**Solution**:
1. Return to main menu (option 17)
2. Select "1. Optimized Reset" or "2. Install System"
3. Wait for application to start
4. Return to testing menu

### Problem: "Cannot connect to API"

**Symptom**:
```
Error: Connection refused
```

**Solution**:
1. Check if Docker containers are running:
   ```bash
   docker ps
   ```
2. Look for `laborforge-dev-api-1` container
3. If not running, restart the application

### Problem: "Test execution timeout"

**Symptom**:
```
⏱️  TIMEOUT
```

**Solution**:
1. Test took longer than 60 seconds
2. Check system resources (CPU/memory)
3. Try running the test again
4. If persistent, check test configuration

### Problem: "No test suites found"

**Symptom**:
```
No test suites found matching criteria.
```

**Solution**:
1. Database may not be seeded
2. Run "1. Optimized Reset" from main menu
3. This will seed the 8 default test suites

### Problem: Tests failing after changes

**Steps**:
1. Run "1. Quick Health Check" to verify system
2. Run "6. Database Health Analysis" to check DB
3. Check recent changes in test execution history (option 12)
4. View detailed results (option 13) for error messages
5. Run specific failing test (option 10) to isolate issue

---

## ❓ FAQ

### Q: How long do tests take?

**A**: 
- Quick Health Check: ~10 seconds
- All Application Tests: ~15-30 seconds
- System Stress Test: ~5-10 minutes
- Individual test suites: ~1-3 seconds each

### Q: Can I run tests from the command line?

**A**: Yes! After running `poetry install`:
```bash
laborforge test --list
laborforge test --category system
laborforge test --suite "System Health Check"
```

### Q: What's the difference between infrastructure and application tests?

**A**:
- **Infrastructure tests**: Check if Docker, databases, and services are working
- **Application tests**: Check if agents, ecosystems, and workflows are functioning

### Q: How often should I run tests?

**A**:
- **After every reset**: Run option 8 (All Application Tests)
- **Before deploying**: Run option 2 (Enhanced Health Check) + option 8
- **During development**: Run specific test suites (option 10)
- **Regular maintenance**: Weekly run of option 8

### Q: Can tests run automatically?

**A**: Not yet, but it's planned! Future features:
- Scheduled test runs (cron)
- Tests on code changes (watch mode)
- CI/CD integration

### Q: What if a test fails?

**A**:
1. Note the execution ID from the output
2. Select option 13 (View Detailed Test Results)
3. Enter the execution ID
4. Review error messages and stack traces
5. Fix the issue
6. Re-run the specific test (option 10)

### Q: How do I add my own tests?

**A**: Currently, tests are seeded from the database. To add custom tests:
1. Create a test suite via the Web UI: `http://localhost:8080/admin/settings/tests`
2. Or add to `modules/seed_test_suites.py`
3. Run a reset to seed the new tests

### Q: Can I run tests in parallel?

**A**: Batch execution with parallel support is planned but not yet implemented. Currently, tests run sequentially.

---

## 📚 Additional Resources

- **Testing System Architecture**: `docs/features/TESTING_SYSTEM_ARCHITECTURE.md`
- **Enterprise Testing Roadmap**: `docs/features/ENTERPRISE_TESTING_ROADMAP.md`
- **Phase 1 Implementation Guide**: `docs/features/TESTING_PHASE1_IMPLEMENTATION.md`
- **Testing System Status**: `docs/features/TESTING_SYSTEM_STATUS.md`

---

## 🎯 Quick Reference Card

| I want to... | Select Option | Time |
|--------------|---------------|------|
| Quick system check | 1 | ~10s |
| Comprehensive health check | 2 | ~30s |
| Run all application tests | 8 | ~30s |
| Test specific feature | 9 or 10 | ~5s |
| See what tests exist | 11 | instant |
| Check test history | 12 | instant |
| Debug a failure | 13 | instant |
| Test agents interactively | 14 | interactive |
| See all available tests | 16 | instant |

---

**End of User Guide**

For technical documentation, see the developer guides in `docs/features/`.

