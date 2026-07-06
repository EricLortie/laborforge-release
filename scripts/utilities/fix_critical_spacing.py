#!/usr/bin/env python3
"""
Targeted fix for only the critical spacing issues that break functionality.

This script only fixes the specific patterns we know are causing functional problems:
- HTTP headers with spaces (Content-Type, etc.)
- MIME types with spaces (application/json, etc.)
- API endpoints with spaces (/api/path)
- Model names with spaces in critical contexts
"""

import re
from pathlib import Path
from typing import List, Tuple


class CriticalSpacingFixer:
    """Targeted fixer for only critical spacing issues."""
    
    def __init__(self, project_root: str = "."):
        self.project_root = Path(project_root)
        
        # Only fix the specific patterns we know break functionality
        self.critical_patterns = [
            # HTTP headers that break API calls
            (r'"Content\s*-\s*Type"', '"Content-Type"'),
            (r'"User\s*-\s*Agent"', '"User-Agent"'),
            (r'"Cache\s*-\s*Control"', '"Cache-Control"'),
            (r'"Accept\s*-\s*Encoding"', '"Accept-Encoding"'),
            
            # MIME types that break content handling
            (r'"application\s*/\s*json"', '"application/json"'),
            (r'"text\s*/\s*plain"', '"text/plain"'),
            (r'"text\s*/\s*html"', '"text/html"'),
            (r'"text\s*/\s*csv"', '"text/csv"'),
            (r'"application\s*/\s*octet\s*-\s*stream"', '"application/octet-stream"'),
            (r'"multipart\s*/\s*form\s*-\s*data"', '"multipart/form-data"'),
            
            # API endpoints that break routing
            (r'"/api\s*/\s*([a-zA-Z0-9_\-/]+)"', r'"/api/\1"'),
            (r"'/api\s*/\s*([a-zA-Z0-9_\-/]+)'", r"'/api/\1'"),
            
            # URLs that break HTTP requests
            (r'https://api\s*-\s*inference\.huggingface\.co', 'https://api-inference.huggingface.co'),
            (r'https://huggingface\.co\s*/\s*api', 'https://huggingface.co/api'),
            (r'https://api\.openai\.com\s*/\s*v1', 'https://api.openai.com/v1'),
            (r'https://api\.anthropic\.com\s*/\s*v1', 'https://api.anthropic.com/v1'),
            (r'https://api\.mistral\.ai\s*/\s*v1', 'https://api.mistral.ai/v1'),
            (r'https://generativelanguage\.googleapis\.com\s*/\s*v1beta', 'https://generativelanguage.googleapis.com/v1beta'),
            
            # Task names that break capability detection
            (r'"text\s*-\s*generation"', '"text-generation"'),
            (r'"text2text\s*-\s*generation"', '"text2text-generation"'),
            (r'"sentence\s*-\s*similarity"', '"sentence-similarity"'),
            (r'"feature\s*-\s*extraction"', '"feature-extraction"'),
            (r'"image\s*-\s*generation"', '"image-generation"'),
            (r'"audio\s*-\s*generation"', '"audio-generation"'),
            (r'"video\s*-\s*generation"', '"video-generation"'),
            (r'"code\s*-\s*generation"', '"code-generation"'),
            (r'"function\s*-\s*calling"', '"function-calling"'),
            (r'"chat\s*-\s*completion"', '"chat-completion"'),
        ]
    
    def find_critical_issues(self) -> List[Tuple[str, int, str, str]]:
        """Find only the critical spacing issues that break functionality."""
        issues = []
        
        # Search only in critical directories
        for directory in ['modules', 'scripts']:
            dir_path = self.project_root / directory
            if not dir_path.exists():
                continue
                
            for file_path in dir_path.rglob('*.py'):
                try:
                    content = file_path.read_text(encoding="utf-8")
                    lines = content.split('\n')
                    
                    for line_num, line in enumerate(lines, 1):
                        for pattern, replacement in self.critical_patterns:
                            matches = list(re.finditer(pattern, line))
                            for match in matches:
                                original = match.group(0)
                                if original != replacement:
                                    issues.append((
                                        str(file_path),
                                        line_num,
                                        original,
                                        replacement
                                    ))
                
                except Exception as e:
                    print(f"Error reading {file_path}: {e}")
        
        return issues
    
    def show_issues(self, issues: List[Tuple[str, int, str, str]]) -> None:
        """Show the critical issues found."""
        if not issues:
            print("✅ No critical spacing issues found!")
            return
        
        print(f"\n🚨 Found {len(issues)} critical spacing issues that break functionality:")
        print("=" * 80)
        
        # Group by file
        by_file = {}
        for file_path, line_num, original, replacement in issues:
            if file_path not in by_file:
                by_file[file_path] = []
            by_file[file_path].append((line_num, original, replacement))
        
        for file_path, file_issues in by_file.items():
            print(f"\n📁 {file_path} ({len(file_issues)} issues)")
            print("-" * 60)
            
            for line_num, original, replacement in file_issues:
                print(f"  Line {line_num}:")
                print(f"    Original: {original}")
                print(f"    Fixed:    {replacement}")
                print()
    
    def fix_issues(self, issues: List[Tuple[str, int, str, str]]) -> int:
        """Fix the critical issues."""
        if not issues:
            print("✅ No issues to fix!")
            return 0
        
        files_fixed = 0
        by_file = {}
        
        # Group by file
        for file_path, line_num, original, replacement in issues:
            if file_path not in by_file:
                by_file[file_path] = []
            by_file[file_path].append((line_num, original, replacement))
        
        for file_path, file_issues in by_file.items():
            try:
                content = Path(file_path).read_text(encoding="utf-8")
                original_content = content
                
                for line_num, original, replacement in file_issues:
                    content = content.replace(original, replacement)
                
                if content != original_content:
                    Path(file_path).write_text(content, encoding="utf-8")
                    files_fixed += 1
                    print(f"✅ Fixed: {file_path}")
            
            except Exception as e:
                print(f"❌ Error fixing {file_path}: {e}")
        
        return files_fixed


def main():
    """Main function with review step."""
    print("🔧 Critical Spacing Issue Fixer")
    print("=" * 50)
    print("This script fixes only the critical spacing issues that break functionality.")
    print()
    
    fixer = CriticalSpacingFixer()
    
    # Find issues
    print("🔍 Searching for critical spacing issues...")
    issues = fixer.find_critical_issues()
    
    if not issues:
        print("✅ No critical spacing issues found!")
        return
    
    # Show issues
    fixer.show_issues(issues)
    
    # Confirm before fixing
    print("=" * 80)
    print("⚠️  REVIEW COMPLETE")
    print("=" * 80)
    
    response = input("\nApply these critical fixes? (y/N): ").strip().lower()
    
    if response in ['y', 'yes']:
        files_fixed = fixer.fix_issues(issues)
        print(f"\n✅ Fixed {files_fixed} files with critical spacing issues")
    else:
        print("❌ Fixes not applied")


if __name__ == "__main__":
    main()



















