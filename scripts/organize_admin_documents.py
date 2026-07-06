#!/usr/bin/env python3
"""
Organize admin ecosystem documents into category-based subfolders.

This script:
1. Analyzes existing documents to determine optimal categories
2. Moves documents to appropriate category subfolders
3. Creates empty category folders for other ecosystems
"""

import os
import shutil
from pathlib import Path
from typing import Dict, List, Tuple

# Category mapping based on file content analysis
CATEGORY_MAPPING = {
    # Documentation category - guides, references, troubleshooting
    'documentation': [
        'APPLICATION_INDEX.md',
        'BACKEND_API_MODULES_GUIDE.md',
        'FRONTEND_PAGES_GUIDE.md',
        'TROUBLESHOOTING_GUIDE.md',
        'admin_guide.md',
        'admin/admin_agent_guide.md',
    ],
    
    # Architecture category - system design, schemas, integration patterns
    'architecture': [
        'CORE_SYSTEMS_GUIDE.md',
        'DATABASE_SCHEMA_REFERENCE.md',
        'MCP_SERVER_INTEGRATION.md',
        'PROMPT_SYSTEM_ARCHITECTURE.md',
        'PERFORMANCE_AND_OPTIMIZATION.md',
        'system_docs.txt',
    ],
    
    # Research papers category - analysis, assessments, meta-analysis
    'research_papers': [
        'META_ANALYSIS.md',
        'SYSTEM_AGENTS_MATRIX_ACCURACY_ASSESSMENT.md',
        'SYSTEM_AGENTS_MATRIX_VERIFIED.md',
        'SYSTEM_AGENTS_MATRIX.md',
    ],
}

# Categories to create as empty folders in other ecosystems
EMPTY_CATEGORIES = ['blog', 'research_papers', 'whitepapers']

# Base paths
IMPORTS_DIR = Path('imports/ecosystems')
ADMIN_DOCS_DIR = IMPORTS_DIR / 'admin' / 'documents'


def analyze_file_content(file_path: Path) -> str:
    """
    Analyze file content to determine category.
    Returns category slug or 'general' if uncertain.
    """
    try:
        content = file_path.read_text(encoding='utf-8', errors='ignore').lower()
        
        # Keywords for each category
        doc_keywords = ['guide', 'reference', 'troubleshooting', 'how-to', 'tutorial', 'api', 'index']
        arch_keywords = ['architecture', 'schema', 'design', 'system', 'integration', 'performance', 'optimization']
        research_keywords = ['analysis', 'assessment', 'matrix', 'meta', 'study', 'research', 'evaluation']
        
        # Count keyword matches
        doc_score = sum(1 for kw in doc_keywords if kw in content[:2000])  # Check first 2000 chars
        arch_score = sum(1 for kw in arch_keywords if kw in content[:2000])
        research_score = sum(1 for kw in research_keywords if kw in content[:2000])
        
        # Determine category
        if research_score > doc_score and research_score > arch_score:
            return 'research_papers'
        elif arch_score > doc_score:
            return 'architecture'
        elif doc_score > 0:
            return 'documentation'
        else:
            return 'general'
    except Exception as e:
        print(f"  ⚠️  Error analyzing {file_path.name}: {e}")
        return 'general'


def organize_admin_documents():
    """Organize admin ecosystem documents into category folders."""
    print("Organizing Admin Ecosystem Documents")
    print("=" * 60)
    
    if not ADMIN_DOCS_DIR.exists():
        print(f"❌ Admin documents directory not found: {ADMIN_DOCS_DIR}")
        return
    
    # Create category folders
    for category in ['documentation', 'architecture', 'research_papers', 'blog', 'whitepapers']:
        category_dir = ADMIN_DOCS_DIR / category
        category_dir.mkdir(exist_ok=True)
        print(f"[OK] Created/verified category folder: {category}/")
    
    # Process files based on mapping
    moved_count = 0
    for category, files in CATEGORY_MAPPING.items():
        category_dir = ADMIN_DOCS_DIR / category
        print(f"\nProcessing {category} category:")
        
        for filename in files:
            # Handle nested files (e.g., admin/admin_agent_guide.md)
            if '/' in filename:
                parts = filename.split('/')
                source_path = ADMIN_DOCS_DIR / parts[0] / parts[1]
                dest_path = category_dir / parts[1]
            else:
                source_path = ADMIN_DOCS_DIR / filename
                dest_path = category_dir / filename
            
            if source_path.exists():
                try:
                    # Create parent directory if needed
                    dest_path.parent.mkdir(parents=True, exist_ok=True)
                    shutil.move(str(source_path), str(dest_path))
                    print(f"  [OK] Moved: {filename} -> {category}/{dest_path.name}")
                    moved_count += 1
                except Exception as e:
                    print(f"  [ERROR] Error moving {filename}: {e}")
            else:
                print(f"  [WARN] File not found: {filename}")
    
    # Handle any remaining files not in mapping
    print(f"\nChecking for unmapped files...")
    remaining_files = []
    for item in ADMIN_DOCS_DIR.iterdir():
        if item.is_file() and item.suffix in ['.md', '.txt', '.mdx']:
            remaining_files.append(item)
        elif item.is_dir() and item.name not in ['documentation', 'architecture', 'research_papers', 'blog', 'whitepapers', 'admin']:
            # Check nested files
            for nested_file in item.rglob('*.md'):
                remaining_files.append(nested_file)
    
    if remaining_files:
        print(f"  Found {len(remaining_files)} unmapped files, analyzing...")
        for file_path in remaining_files:
            category = analyze_file_content(file_path)
            category_dir = ADMIN_DOCS_DIR / category
            dest_path = category_dir / file_path.name
            
            try:
                # Handle nested paths
                if file_path.parent != ADMIN_DOCS_DIR:
                    dest_path = category_dir / file_path.relative_to(ADMIN_DOCS_DIR)
                    dest_path.parent.mkdir(parents=True, exist_ok=True)
                
                shutil.move(str(file_path), str(dest_path))
                print(f"  [OK] Auto-categorized: {file_path.name} -> {category}/")
                moved_count += 1
            except Exception as e:
                print(f"  [ERROR] Error moving {file_path.name}: {e}")
    
    # Clean up empty admin subfolder if it exists
    admin_subfolder = ADMIN_DOCS_DIR / 'admin'
    if admin_subfolder.exists() and not any(admin_subfolder.iterdir()):
        try:
            admin_subfolder.rmdir()
            print(f"\n[OK] Removed empty admin/ subfolder")
        except:
            pass
    
    print(f"\n[OK] Completed! Moved {moved_count} files to category folders.")


def create_empty_category_folders():
    """Create empty category folders for all other ecosystems."""
    print("\nCreating Empty Category Folders for Other Ecosystems")
    print("=" * 60)
    
    created_count = 0
    for ecosystem_dir in IMPORTS_DIR.iterdir():
        if not ecosystem_dir.is_dir():
            continue
        
        ecosystem_name = ecosystem_dir.name
        if ecosystem_name == 'admin':
            continue  # Skip admin, already processed
        
        docs_dir = ecosystem_dir / 'documents'
        if not docs_dir.exists():
            docs_dir.mkdir(parents=True, exist_ok=True)
            print(f"[OK] Created documents/ folder for {ecosystem_name}")
        
        # Create empty category folders
        for category in EMPTY_CATEGORIES:
            category_dir = docs_dir / category
            if not category_dir.exists():
                category_dir.mkdir(exist_ok=True)
                # Create .gitkeep to preserve empty folders
                (category_dir / '.gitkeep').touch()
                print(f"  [OK] Created {category}/ folder for {ecosystem_name}")
                created_count += 1
            else:
                print(f"  [INFO] {category}/ already exists for {ecosystem_name}")
    
    print(f"\n[OK] Created {created_count} new category folders across ecosystems.")


def main():
    """Main execution function."""
    print("Document Organization Script")
    print("=" * 60)
    print()
    
    # Change to project root if needed
    if not IMPORTS_DIR.exists():
        print("[ERROR] imports/ecosystems directory not found. Run from project root.")
        return
    
    # Organize admin documents
    organize_admin_documents()
    
    # Create empty folders for other ecosystems
    create_empty_category_folders()
    
    print("\n" + "=" * 60)
    print("[OK] Document organization complete!")
    print("\nNext steps:")
    print("  1. Review the categorized files in imports/ecosystems/admin/documents/")
    print("  2. Move any files that were miscategorized")
    print("  3. Add content to blog/, research_papers/, and whitepapers/ folders as needed")


if __name__ == '__main__':
    main()

