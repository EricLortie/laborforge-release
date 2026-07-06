"""
Comprehensive SQLAlchemy Schema Introspection Toolkit

This script provides deep introspection of both:
1. SQLAlchemy models (from models.py)
2. Actual database schema (from PostgreSQL)
3. Comparison between the two (drift detection)

Uses built-in SQLAlchemy Inspector and Alembic compare_metadata.
"""

import sys
from pathlib import Path
from typing import Dict, List, Set, Tuple, Any
from collections import defaultdict
from datetime import datetime
import warnings

# Add project root to path
sys.path.insert(0, str(Path(__file__).parent.parent.parent))

from sqlalchemy import inspect, MetaData, create_engine
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext

# Suppress SQLAlchemy warnings about unknown types (e.g., pgvector's 'vector' type)
warnings.filterwarnings('ignore', message='Did not recognize type')

from modules.models import Base
from modules.database import DATABASE_URL


class SchemaInspector:
    """Comprehensive schema introspection and analysis"""
    
    def __init__(self, db_url: str = None):
        self.db_url = db_url or DATABASE_URL
        self.engine = create_engine(self.db_url)
        self.inspector = inspect(self.engine)
        self.metadata = Base.metadata
        
    def get_all_tables(self) -> Dict[str, Any]:
        """Get all tables from actual database"""
        tables = {}
        for table_name in self.inspector.get_table_names():
            tables[table_name] = {
                'columns': self.inspector.get_columns(table_name),
                'foreign_keys': self.inspector.get_foreign_keys(table_name),
                'indexes': self.inspector.get_indexes(table_name),
                'primary_key': self.inspector.get_pk_constraint(table_name),
                'unique_constraints': self.inspector.get_unique_constraints(table_name),
            }
        return tables
    
    def get_all_models(self) -> Dict[str, Any]:
        """Get all SQLAlchemy models from metadata"""
        models = {}
        for table_name, table in self.metadata.tables.items():
            models[table_name] = {
                'columns': [
                    {
                        'name': col.name,
                        'type': str(col.type),
                        'nullable': col.nullable,
                        'primary_key': col.primary_key,
                        'foreign_keys': [str(fk) for fk in col.foreign_keys],
                        'default': str(col.default) if col.default else None,
                    }
                    for col in table.columns
                ],
                'foreign_keys': [
                    {
                        'constrained_columns': [fk.parent.name],
                        'referred_table': fk.column.table.name,
                        'referred_columns': [fk.column.name],
                    }
                    for fk in table.foreign_keys
                ],
                'indexes': [
                    {
                        'name': idx.name,
                        'columns': [col.name for col in idx.columns],
                        'unique': idx.unique,
                    }
                    for idx in table.indexes
                ],
                'primary_key': [col.name for col in table.primary_key.columns],
            }
        return models
    
    def detect_drift(self) -> List[Dict[str, Any]]:
        """
        Detect drift between SQLAlchemy models and actual database schema.
        Uses Alembic's compare_metadata for accurate detection.
        """
        migration_context = MigrationContext.configure(self.engine.connect())
        
        # Compare metadata
        diff = compare_metadata(migration_context, self.metadata)
        
        drift_items = []
        for item in diff:
            operation = item[0]  # 'add_table', 'remove_table', 'add_column', etc.
            
            if operation == 'add_table':
                table = item[1]
                drift_items.append({
                    'type': 'missing_table_in_db',
                    'table': table.name,
                    'severity': 'high',
                    'description': f"Table '{table.name}' exists in models but not in database"
                })
            
            elif operation == 'remove_table':
                table = item[1]
                drift_items.append({
                    'type': 'extra_table_in_db',
                    'table': table.name,
                    'severity': 'medium',
                    'description': f"Table '{table.name}' exists in database but not in models"
                })
            
            elif operation == 'add_column':
                schema, table_name, column = item[1], item[2], item[3]
                drift_items.append({
                    'type': 'missing_column_in_db',
                    'table': table_name,
                    'column': column.name,
                    'severity': 'high',
                    'description': f"Column '{table_name}.{column.name}' exists in models but not in database"
                })
            
            elif operation == 'remove_column':
                schema, table_name, column = item[1], item[2], item[3]
                drift_items.append({
                    'type': 'extra_column_in_db',
                    'table': table_name,
                    'column': column.name,
                    'severity': 'medium',
                    'description': f"Column '{table_name}.{column.name}' exists in database but not in models"
                })
            
            elif operation == 'modify_type':
                schema, table_name, column_name, existing_type, new_type = item[1:]
                drift_items.append({
                    'type': 'column_type_mismatch',
                    'table': table_name,
                    'column': column_name,
                    'severity': 'high',
                    'description': f"Column '{table_name}.{column_name}' type mismatch: DB has {existing_type}, model has {new_type}"
                })
            
            elif operation == 'modify_nullable':
                schema, table_name, column_name, existing_nullable, new_nullable = item[1:]
                drift_items.append({
                    'type': 'nullable_mismatch',
                    'table': table_name,
                    'column': column_name,
                    'severity': 'medium',
                    'description': f"Column '{table_name}.{column_name}' nullable mismatch: DB={existing_nullable}, model={new_nullable}"
                })
            
            else:
                # Other operations (add_constraint, remove_constraint, etc.)
                drift_items.append({
                    'type': 'other_drift',
                    'operation': operation,
                    'severity': 'low',
                    'description': f"Schema difference detected: {operation} - {item[1:]}"
                })
        
        return drift_items
    
    def analyze_relationships(self) -> Dict[str, Any]:
        """Analyze foreign key relationships and detect potential issues"""
        relationships = defaultdict(lambda: {'outgoing': [], 'incoming': []})
        
        for table_name, table in self.metadata.tables.items():
            for fk in table.foreign_keys:
                referred_table = fk.column.table.name
                
                relationships[table_name]['outgoing'].append({
                    'to': referred_table,
                    'column': fk.parent.name,
                    'referred_column': fk.column.name,
                })
                
                relationships[referred_table]['incoming'].append({
                    'from': table_name,
                    'column': fk.parent.name,
                    'referred_column': fk.column.name,
                })
        
        return dict(relationships)
    
    def categorize_by_ecosystem(self) -> Dict[str, List[str]]:
        """Categorize models into system vs ecosystem based on ecosystem_id presence"""
        system_models = []
        ecosystem_models = []
        
        for table_name, table in self.metadata.tables.items():
            has_ecosystem_id = 'ecosystem_id' in [col.name for col in table.columns]
            
            if has_ecosystem_id:
                ecosystem_models.append(table_name)
            else:
                system_models.append(table_name)
        
        return {
            'system': sorted(system_models),
            'ecosystem': sorted(ecosystem_models),
        }
    
    def generate_report(self, output_file: str = None):
        """Generate comprehensive schema analysis report"""
        
        print("=" * 80)
        print("LABORFORGE SCHEMA INTROSPECTION REPORT")
        print("=" * 80)
        print(f"Generated: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
        print(f"Database: {self.db_url.split('@')[-1] if '@' in self.db_url else 'local'}")
        print()
        
        # 1. Model vs Database Comparison
        print("=" * 80)
        print("1. MODEL vs DATABASE COMPARISON")
        print("=" * 80)
        
        db_tables = self.get_all_tables()
        model_tables = self.get_all_models()
        
        print(f"\nTables in Database: {len(db_tables)}")
        print(f"Tables in Models:   {len(model_tables)}")
        
        # Tables only in models
        only_in_models = set(model_tables.keys()) - set(db_tables.keys())
        if only_in_models:
            print(f"\n[!] Tables in models but NOT in database: {len(only_in_models)}")
            for table in sorted(only_in_models):
                print(f"    - {table}")
        
        # Tables only in database
        only_in_db = set(db_tables.keys()) - set(model_tables.keys())
        if only_in_db:
            print(f"\n[!] Tables in database but NOT in models: {len(only_in_db)}")
            for table in sorted(only_in_db):
                print(f"    - {table}")
        
        # 2. Drift Detection
        print("\n" + "=" * 80)
        print("2. SCHEMA DRIFT DETECTION")
        print("=" * 80)
        
        drift_items = self.detect_drift()
        
        if not drift_items:
            print("\n[X] No drift detected! Models and database are in sync.")
        else:
            print(f"\n[!] {len(drift_items)} drift items detected:")
            
            # Group by severity
            by_severity = defaultdict(list)
            for item in drift_items:
                by_severity[item['severity']].append(item)
            
            for severity in ['high', 'medium', 'low']:
                items = by_severity[severity]
                if items:
                    print(f"\n{severity.upper()} SEVERITY ({len(items)} items):")
                    for item in items:
                        print(f"  - {item['description']}")
        
        # 3. Ecosystem Categorization
        print("\n" + "=" * 80)
        print("3. SYSTEM vs ECOSYSTEM CATEGORIZATION")
        print("=" * 80)
        
        categorization = self.categorize_by_ecosystem()
        
        print(f"\nSystem Models (no ecosystem_id): {len(categorization['system'])}")
        for table in categorization['system']:
            print(f"  - {table}")
        
        print(f"\nEcosystem Models (has ecosystem_id): {len(categorization['ecosystem'])}")
        for table in categorization['ecosystem']:
            print(f"  - {table}")
        
        # 4. Relationship Analysis
        print("\n" + "=" * 80)
        print("4. FOREIGN KEY RELATIONSHIPS")
        print("=" * 80)
        
        relationships = self.analyze_relationships()
        
        # Find tables with most relationships
        by_relationship_count = sorted(
            [(table, len(data['outgoing']) + len(data['incoming'])) 
             for table, data in relationships.items()],
            key=lambda x: x[1],
            reverse=True
        )
        
        print(f"\nTop 10 Most Connected Tables:")
        for table, count in by_relationship_count[:10]:
            out_count = len(relationships[table]['outgoing'])
            in_count = len(relationships[table]['incoming'])
            print(f"  {table}: {count} total ({out_count} outgoing, {in_count} incoming)")
        
        # Detect cross-database relationships (system <-> ecosystem)
        print("\n" + "=" * 80)
        print("5. CROSS-DATABASE RELATIONSHIPS (System <-> Ecosystem)")
        print("=" * 80)
        
        system_tables = set(categorization['system'])
        ecosystem_tables = set(categorization['ecosystem'])
        
        cross_db_relationships = []
        for table, data in relationships.items():
            table_is_system = table in system_tables
            
            for rel in data['outgoing']:
                target_is_system = rel['to'] in system_tables
                
                if table_is_system != target_is_system:
                    cross_db_relationships.append({
                        'from': table,
                        'from_type': 'system' if table_is_system else 'ecosystem',
                        'to': rel['to'],
                        'to_type': 'system' if target_is_system else 'ecosystem',
                        'column': rel['column'],
                    })
        
        if cross_db_relationships:
            print(f"\n[!] {len(cross_db_relationships)} cross-database relationships detected:")
            for rel in cross_db_relationships:
                print(f"  {rel['from']} ({rel['from_type']}) -> {rel['to']} ({rel['to_type']}) via {rel['column']}")
        else:
            print("\n[X] No cross-database relationships detected.")
        
        # 6. Summary
        print("\n" + "=" * 80)
        print("SUMMARY")
        print("=" * 80)
        
        drift_count = len(drift_items)
        high_severity = len([d for d in drift_items if d['severity'] == 'high'])
        
        print(f"\nTotal Tables: {len(model_tables)}")
        print(f"System Tables: {len(categorization['system'])}")
        print(f"Ecosystem Tables: {len(categorization['ecosystem'])}")
        print(f"Drift Items: {drift_count} ({high_severity} high severity)")
        print(f"Cross-DB Relationships: {len(cross_db_relationships)}")
        
        if drift_count > 0:
            print("\n[!] ACTION REQUIRED: Schema drift detected. Run migrations or reset database.")
        else:
            print("\n[X] Schema is healthy and in sync.")
        
        print()
        
        # Write to file if specified
        if output_file:
            # TODO: Implement file output
            pass


def main():
    """Run comprehensive schema introspection"""
    
    print("LaborForge Schema Inspector")
    print("=" * 80)
    print()
    
    try:
        inspector = SchemaInspector()
        inspector.generate_report()
        
    except Exception as e:
        print(f"ERROR: {e}")
        import traceback
        traceback.print_exc()
        sys.exit(1)


if __name__ == "__main__":
    main()

