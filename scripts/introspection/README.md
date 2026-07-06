# LaborForge Schema Introspection Toolkit

Comprehensive tools for analyzing, visualizing, and managing your database schema.

## 🎯 What This Solves

- **Schema Drift Detection**: Automatically detect when models.py doesn't match the actual database
- **Visual Documentation**: Generate ERD diagrams in multiple formats (PNG, PDF, DOT, Markdown)
- **Relationship Analysis**: Understand foreign key relationships and cross-database dependencies
- **System vs Ecosystem Categorization**: Identify which models belong in system vs ecosystem databases
- **Migration Planning**: Get actionable insights before creating migrations

## 🛠️ Tools Included

### 1. Schema Inspector (`schema_inspector.py`)
**Comprehensive introspection using SQLAlchemy Inspector + Alembic**

```bash
# Run inside Docker container
docker exec laborforge-dev-api-1 python scripts/introspection/schema_inspector.py

# Or from host (if Python environment configured)
python scripts/introspection/schema_inspector.py
```

**What it reports:**
- ✅ Model vs Database comparison (tables, columns, types)
- ✅ Schema drift detection (missing columns, type mismatches, etc.)
- ✅ System vs Ecosystem categorization (based on `ecosystem_id`)
- ✅ Foreign key relationship analysis
- ✅ Cross-database relationship detection (for multi-DB architecture)

**Output:**
```
================================================================================
LABORFORGE SCHEMA INTROSPECTION REPORT
================================================================================
Generated: 2025-10-31 14:23:45
Database: localhost/laborforge

================================================================================
1. MODEL vs DATABASE COMPARISON
================================================================================

Tables in Database: 63
Tables in Models:   63

================================================================================
2. SCHEMA DRIFT DETECTION
================================================================================

[!] 1 drift items detected:

HIGH SEVERITY (1 items):
  - Column 'workflow_node_executions.execution_order' exists in models but not in database

================================================================================
3. SYSTEM vs ECOSYSTEM CATEGORIZATION
================================================================================

System Models (no ecosystem_id): 15
  - users
  - user_sessions
  - ecosystems
  - provider_models
  ...

Ecosystem Models (has ecosystem_id): 48
  - agents
  - conversations
  - messages
  ...

================================================================================
SUMMARY
================================================================================

Total Tables: 63
System Tables: 15
Ecosystem Tables: 48
Drift Items: 1 (1 high severity)
Cross-DB Relationships: 12

[!] ACTION REQUIRED: Schema drift detected. Run migrations or reset database.
```

### 2. ERD Generator (`generate_erd.py`)
**Visual schema diagrams using ERAlchemy2**

```bash
# Generate PNG (default)
docker exec laborforge-dev-api-1 python scripts/introspection/generate_erd.py

# Generate PDF
docker exec laborforge-dev-api-1 python scripts/introspection/generate_erd.py --output docs/architecture/database/schema.pdf

# Generate all formats (PNG, PDF, DOT, Markdown)
docker exec laborforge-dev-api-1 python scripts/introspection/generate_erd.py --all-formats

# Generate categorized ERDs (system vs ecosystem)
docker exec laborforge-dev-api-1 python scripts/introspection/generate_erd.py --by-category
```

**Output formats:**
- **PNG**: High-resolution diagram for documentation
- **PDF**: Print-ready format
- **DOT**: GraphViz source (editable)
- **Markdown**: Text-based representation

**Output location:** `docs/architecture/database/erd/`

### 3. Model Analyzer (`analyze_models.py`)
**AST-based Python code analysis**

```bash
docker exec laborforge-dev-api-1 python scripts/analyze_models.py > model_analysis_report.txt
```

**What it analyzes:**
- Parses `modules/models.py` using Python AST
- Extracts model classes, foreign keys, relationships
- Categorizes into system vs ecosystem
- Identifies models needing review

## 📦 Dependencies

### Python Packages (in `docker/requirements.txt`):
- **eralchemy2>=1.4.0**: ERD generation from SQLAlchemy models
- **sqlacodegen>=3.0.0**: Reverse engineering (future use)

### System Packages (in `docker/Dockerfile`):
- **graphviz**: System-level Graphviz executable
- **libgraphviz-dev**: Development libraries for pygraphviz
- **pkg-config**: Build tool for compiling pygraphviz

**To install, rebuild the container:**
```bash
docker compose -f docker/docker-compose.dev.yml up -d --build api
```

**Note**: You cannot install these via `pip install` alone because eralchemy2 requires the system-level Graphviz libraries. A container rebuild is required.

## 🚀 Quick Start

### Run All Analysis Tools

```bash
# 1. Schema introspection (drift detection)
docker exec laborforge-dev-api-1 python scripts/introspection/schema_inspector.py

# 2. Generate ERD diagrams
docker exec laborforge-dev-api-1 python scripts/introspection/generate_erd.py --all-formats

# 3. Model analysis (AST-based)
docker exec laborforge-dev-api-1 python scripts/analyze_models.py > model_analysis_report.txt
```

### Integrate with Launcher

The schema introspection tools are integrated into `installer/launcher.py`:

```bash
python installer/launcher.py
```

Select: **"Schema Analysis & Visualization"**

## 🔍 Use Cases

### 1. Before Creating a Migration

```bash
# Check for drift
docker exec laborforge-dev-api-1 python scripts/introspection/schema_inspector.py

# If drift detected:
# - Review the report
# - Create migration: docker exec laborforge-dev-api-1 alembic revision --autogenerate -m "description"
# - Apply: docker exec laborforge-dev-api-1 alembic upgrade head
```

### 2. Planning Multi-Database Architecture

```bash
# Analyze system vs ecosystem categorization
docker exec laborforge-dev-api-1 python scripts/introspection/schema_inspector.py

# Review cross-database relationships
# Plan data residency policies
```

### 3. Documentation & Onboarding

```bash
# Generate visual ERD for docs
docker exec laborforge-dev-api-1 python scripts/introspection/generate_erd.py --output docs/architecture/database/schema.png

# Generate PDF for presentations
docker exec laborforge-dev-api-1 python scripts/introspection/generate_erd.py --output docs/architecture/database/schema.pdf
```

### 4. Debugging Migration Issues

```bash
# Detect what's out of sync
docker exec laborforge-dev-api-1 python scripts/introspection/schema_inspector.py

# Compare with Alembic history
docker exec laborforge-dev-api-1 alembic history
docker exec laborforge-dev-api-1 alembic current
```

## 🏗️ Architecture

### How It Works

```
┌─────────────────────────────────────────────────────────────┐
│                  Schema Introspection Toolkit                │
└─────────────────────────────────────────────────────────────┘
                              │
              ┌───────────────┼───────────────┐
              │               │               │
              ▼               ▼               ▼
    ┌─────────────┐  ┌─────────────┐  ┌─────────────┐
    │  Inspector  │  │ ERD Generator│  │   Analyzer  │
    │   (Runtime) │  │   (Visual)   │  │    (AST)    │
    └─────────────┘  └─────────────┘  └─────────────┘
              │               │               │
              ▼               ▼               ▼
    ┌─────────────┐  ┌─────────────┐  ┌─────────────┐
    │ SQLAlchemy  │  │ ERAlchemy2  │  │   Python    │
    │  Inspector  │  │  + Graphviz │  │     AST     │
    └─────────────┘  └─────────────┘  └─────────────┘
              │               │               │
              └───────────────┼───────────────┘
                              ▼
                    ┌─────────────────┐
                    │  PostgreSQL DB  │
                    │  + models.py    │
                    └─────────────────┘
```

### Data Sources

1. **SQLAlchemy Metadata** (`Base.metadata`)
   - Defined in `modules/models.py`
   - Represents the "desired state"

2. **Database Inspector** (`sqlalchemy.inspect()`)
   - Queries actual PostgreSQL schema
   - Represents the "current state"

3. **Alembic Compare** (`compare_metadata()`)
   - Diff between metadata and database
   - Detects drift

## 🔧 Advanced Usage

### Custom Filtering

```python
from scripts.introspection.schema_inspector import SchemaInspector

inspector = SchemaInspector()

# Get only ecosystem models
categorization = inspector.categorize_by_ecosystem()
ecosystem_models = categorization['ecosystem']

# Analyze specific relationships
relationships = inspector.analyze_relationships()
agent_relationships = relationships['agents']
```

### Programmatic Access

```python
# Detect drift programmatically
drift_items = inspector.detect_drift()

high_severity = [d for d in drift_items if d['severity'] == 'high']

if high_severity:
    print(f"CRITICAL: {len(high_severity)} high-severity drift items")
    for item in high_severity:
        print(f"  - {item['description']}")
```

### CI/CD Integration

```bash
# Add to CI pipeline
docker exec laborforge-dev-api-1 python scripts/introspection/schema_inspector.py > schema_report.txt

# Check for drift
if grep -q "ACTION REQUIRED" schema_report.txt; then
    echo "Schema drift detected!"
    exit 1
fi
```

## 📚 Related Documentation

- **Migration Guide**: `docs/development/ALEMBIC_MIGRATION_GUIDE.md`
- **Drift Analysis**: `docs/analysis/MIGRATION_DRIFT_ANALYSIS.md`
- **Database Architecture**: `docs/architecture/database/`
- **Cursor Rules**: `.cursorrules` (Database Migrations section)

## 🎓 Best Practices

1. **Run before every migration**
   ```bash
   docker exec laborforge-dev-api-1 python scripts/introspection/schema_inspector.py
   ```

2. **Generate ERDs after major schema changes**
   ```bash
   docker exec laborforge-dev-api-1 python scripts/introspection/generate_erd.py --all-formats
   ```

3. **Review cross-database relationships** when planning multi-DB architecture

4. **Keep ERDs in version control** for documentation and change tracking

5. **Automate in CI/CD** to catch drift early

## 🐛 Troubleshooting

### "eralchemy2 not installed" or "Graphviz executable not found"

**Solution**: Rebuild the container to install both Python packages and system dependencies:

```bash
docker compose -f docker/docker-compose.dev.yml up -d --build api
```

**Why?** ERAlchemy2 requires:
1. Python package `eralchemy2` (installed via pip)
2. System package `graphviz` (installed via apt-get)
3. Development libraries `libgraphviz-dev` (for compiling pygraphviz)

All three are now included in `docker/Dockerfile` and will be installed during the build.

### "Failed building wheel for pygraphviz"

This error occurs if you try to `pip install` without the system dependencies. **Solution**: Rebuild the container as shown above.

### "Connection refused"

Ensure PostgreSQL is running:
```bash
docker ps | grep postgres
docker logs laborforge-dev-postgres-1
```

### "No module named 'modules'"

Run from project root or use Docker exec:
```bash
docker exec laborforge-dev-api-1 python scripts/introspection/schema_inspector.py
```

## 🚀 Future Enhancements

- [ ] **Atlas CLI integration** for declarative schema management
- [ ] **Automated drift alerts** via Slack/email
- [ ] **Historical drift tracking** (store reports over time)
- [ ] **Interactive web UI** for schema exploration
- [ ] **Schema diff visualization** (before/after migrations)
- [ ] **Export to Mermaid** for markdown-native diagrams
- [ ] **Integration with MCP Admin** for agent-driven analysis

## 📝 License

Part of LaborForge platform. See main project LICENSE.

---

**Questions?** Check `docs/architecture/AI_AGENT_REFERENCE_INDEX.md` or ask in #dev-database

