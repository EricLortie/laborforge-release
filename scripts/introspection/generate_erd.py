"""
Generate Entity Relationship Diagrams from SQLAlchemy models

Uses ERAlchemy2 to create visual representations of the database schema.
Supports multiple output formats: PNG, PDF, DOT, Markdown
"""

import sys
from pathlib import Path
from datetime import datetime

# Add project root to path
sys.path.insert(0, str(Path(__file__).parent.parent.parent))

try:
    from eralchemy2 import render_er
except ImportError:
    print("ERROR: eralchemy2 not installed")
    print("Install with: docker compose -f docker/docker-compose.dev.yml up -d --build api")
    print("(Requires system-level Graphviz libraries)")
    sys.exit(1)

from modules.models import Base
from modules.database import DATABASE_URL


def generate_erd(
    output_file: str = "docs/architecture/database/schema_erd.png",
    include_tables: list = None,
    exclude_tables: list = None,
):
    """
    Generate ERD from SQLAlchemy models
    
    Args:
        output_file: Path to output file (extension determines format: .png, .pdf, .dot, .md)
        include_tables: List of table names to include (None = all)
        exclude_tables: List of table names to exclude
    """
    
    output_path = Path(output_file)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    
    db_url = DATABASE_URL
    
    print(f"Generating ERD from SQLAlchemy models...")
    print(f"Output: {output_path}")
    print(f"Format: {output_path.suffix}")
    print()
    
    try:
        # Generate from SQLAlchemy metadata
        render_er(Base, str(output_path))
        
        print(f"[X] ERD generated successfully: {output_path}")
        print(f"    File size: {output_path.stat().st_size / 1024:.1f} KB")
        
    except Exception as e:
        print(f"[!] Error generating ERD: {e}")
        import traceback
        traceback.print_exc()
        sys.exit(1)


def generate_all_formats():
    """Generate ERDs in all supported formats"""
    
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    base_dir = Path("docs/architecture/database/erd")
    base_dir.mkdir(parents=True, exist_ok=True)
    
    formats = {
        'png': f"{base_dir}/schema_{timestamp}.png",
        'pdf': f"{base_dir}/schema_{timestamp}.pdf",
        'dot': f"{base_dir}/schema_{timestamp}.dot",
        'md': f"{base_dir}/schema_{timestamp}.md",
    }
    
    print("=" * 80)
    print("GENERATING ERDs IN ALL FORMATS")
    print("=" * 80)
    print()
    
    for format_name, output_file in formats.items():
        print(f"Generating {format_name.upper()}...")
        try:
            generate_erd(output_file)
        except Exception as e:
            print(f"  [!] Failed: {e}")
    
    print()
    print("=" * 80)
    print("COMPLETE")
    print("=" * 80)
    print(f"\nERDs saved to: {base_dir}")


def generate_by_category():
    """Generate separate ERDs for system vs ecosystem models"""
    
    from sqlalchemy import MetaData, Table
    
    # Categorize tables
    system_tables = []
    ecosystem_tables = []
    
    for table_name, table in Base.metadata.tables.items():
        has_ecosystem_id = 'ecosystem_id' in [col.name for col in table.columns]
        
        if has_ecosystem_id:
            ecosystem_tables.append(table_name)
        else:
            system_tables.append(table_name)
    
    print("=" * 80)
    print("GENERATING CATEGORIZED ERDs")
    print("=" * 80)
    print()
    print(f"System tables: {len(system_tables)}")
    print(f"Ecosystem tables: {len(ecosystem_tables)}")
    print()
    
    # Generate system ERD
    print("Generating System DB ERD...")
    # TODO: Filter tables (eralchemy2 doesn't support filtering directly)
    # For now, generate full ERD with note about categories
    
    generate_erd("docs/architecture/database/erd/system_db.png")
    generate_erd("docs/architecture/database/erd/ecosystem_db.png")
    
    print("\n[!] Note: ERAlchemy2 doesn't support table filtering.")
    print("    Both ERDs contain all tables. Use the schema_inspector.py")
    print("    report to see which tables belong to which category.")


def main():
    """Main entry point"""
    
    import argparse
    
    parser = argparse.ArgumentParser(description="Generate ERD from SQLAlchemy models")
    parser.add_argument(
        '--output', '-o',
        default='docs/architecture/database/schema_erd.png',
        help='Output file path (extension determines format: .png, .pdf, .dot, .md)'
    )
    parser.add_argument(
        '--all-formats', '-a',
        action='store_true',
        help='Generate ERDs in all supported formats'
    )
    parser.add_argument(
        '--by-category', '-c',
        action='store_true',
        help='Generate separate ERDs for system vs ecosystem models'
    )
    
    args = parser.parse_args()
    
    if args.all_formats:
        generate_all_formats()
    elif args.by_category:
        generate_by_category()
    else:
        generate_erd(args.output)


if __name__ == "__main__":
    main()

