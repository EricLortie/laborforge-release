# Test Import System

This directory contains test definitions that are imported into the LaborForge system at startup. The system follows the same pattern as other import systems (ecosystems, users, agents) for consistency.

## Directory Structure

```
imports/tests/
├── system/                    # System-level tests
│   ├── test_suites.csv       # Test suite definitions
│   ├── test_prompts.csv      # Test prompt definitions
│   └── test_variables.csv    # Test variable definitions
├── tenant/                   # Tenant isolation smoke suites
├── workflow/                 # LangGraph workflow validation suites
├── langsmith/                # LangSmith integration checks
├── functional/                # Functional tests (future)
├── integration/               # Integration tests (future)
└── performance/               # Performance tests (future)
```

## CSV File Formats

### test_suites.csv

Defines test suites with the following columns:

| Column | Type | Required | Description |
|--------|------|----------|-------------|
| name | string | Yes | Human-readable name of the test suite |
| slug | string | Yes | Unique identifier for the test suite |
| description | string | No | Description of what the test suite does |
| category | string | Yes | Category/subfolder name (auto-filled) |
| test_type | string | No | Type of test (functional, performance, etc.) |
| execution_mode | string | No | How the test runs (manual, system_start, scheduled) |
| schedule_cron | string | No | Cron expression for scheduled tests |
| requires_agents | boolean | No | Whether the test requires agents (true/false) |
| ecosystem_slug | string | No | Ecosystem slug to associate with |
| agent_ids | string | No | Comma-separated list of agent slugs |
| is_active | boolean | No | Whether the test suite is active (true/false) |
| timeout_seconds | integer | No | Test timeout in seconds (default: 300) |
| max_retries | integer | No | Maximum retry attempts (default: 1) |
| parallel_execution | boolean | No | Whether tests can run in parallel (true/false) |
| tags | string | No | Comma-separated list of tags |
| test_config | JSON | No | JSON configuration object |
| variables | JSON | No | JSON variables object |

### test_prompts.csv

Defines test prompts with the following columns:

| Column | Type | Required | Description |
|--------|------|----------|-------------|
| name | string | Yes | Human-readable name of the prompt |
| description | string | No | Description of the prompt |
| prompt_type | string | No | Type of prompt (system, instruction, etc.) |
| content | string | Yes | The actual prompt content |
| test_suite_slug | string | No | Slug of the test suite this prompt belongs to |
| ecosystem_slug | string | No | Ecosystem slug to associate with |
| is_system_prompt | boolean | No | Whether this is a system prompt (true/false) |
| priority | integer | No | Priority order (default: 1) |
| is_active | boolean | No | Whether the prompt is active (true/false) |
| tags | string | No | Comma-separated list of tags |

### test_variables.csv

Defines test variables with the following columns:

| Column | Type | Required | Description |
|--------|------|----------|-------------|
| name | string | Yes | Variable name |
| value | string | No | Variable value |
| value_type | string | No | Data type (string, integer, float, boolean) |
| test_suite_slug | string | No | Slug of the test suite this variable belongs to |
| is_global | boolean | No | Whether this is a global variable (true/false) |
| is_encrypted | boolean | No | Whether the value is encrypted (true/false) |
| is_required | boolean | No | Whether this variable is required (true/false) |
| default_value | string | No | Default value if none provided |
| description | string | No | Description of the variable |

## Import Process

1. **Startup**: The test import system runs during application startup
2. **Directory Scan**: Scans the `/import/tests/` directory for subdirectories
3. **Category Processing**: Processes each category subdirectory in order
4. **File Import**: Imports CSV files in the order: test_suites.csv, test_prompts.csv, test_variables.csv
5. **Relationship Building**: Establishes relationships between test suites, prompts, and variables
6. **Database Insertion**: Inserts all test definitions into the database

## Example Test Suite

The `system` category includes several example test suites:

- **Test System Self-Test**: A meta-test that validates the test system itself
- **System Health Check**: Comprehensive system health and connectivity tests
- **System Performance Baseline**: Performance monitoring and baseline establishment
- **Test Import System Validation**: Validates the test import system functionality

## Adding New Test Categories

To add a new test category:

1. Create a new subdirectory under `/import/tests/`
2. Add the required CSV files (test_suites.csv, test_prompts.csv, test_variables.csv)
3. Follow the CSV format specifications above
4. The system will automatically import the new tests on next startup

## Integration with Frontend

Imported tests are automatically available in the Tests tab of the Settings page, where they can be:

- Viewed in card format with relevant data
- Modified and configured
- Executed manually or scheduled
- Monitored for results and performance 