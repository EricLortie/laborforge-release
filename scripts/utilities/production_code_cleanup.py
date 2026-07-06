#!/usr/bin/env python3
"""
Production-Ready Code Cleanup System for LaborForge.

This is a conservative, safe, and comprehensive code cleanup system that:
1. Uses industry-standard tools (black, isort, flake8)
2. Applies changes incrementally with validation
3. Creates backups before making changes
4. Provides detailed reporting and rollback capabilities
5. Follows best practices for large codebases

Usage:
    python scripts/utilities/production_code_cleanup.py [command]

Commands:
    analyze    - Analyze code quality without making changes
    format     - Apply safe formatting (black + isort)
    lint       - Run linting checks
    fix        - Apply safe fixes (format + basic lint fixes)
    full       - Full cleanup (format + lint + fix)
    report     - Generate comprehensive quality report
    rollback   - Rollback last changes using backup
"""

import os
import sys
import subprocess
import shutil
import json
from pathlib import Path
from datetime import datetime
from typing import Dict, List, Any, Optional
import argparse

class ProductionCodeCleanup:
    def __init__(self):
        self.project_root = Path.cwd()
        self.backup_dir = self.project_root / ".code_cleanup_backups"
        self.reports_dir = self.project_root / "reports" / "code_quality"
        self.tools = {
            'black': 'python -m black',
            'isort': 'python -m isort', 
            'flake8': 'python -m flake8',
            'pycodestyle': 'python -m pycodestyle'
        }
        
        # Ensure directories exist
        self.backup_dir.mkdir(exist_ok=True)
        self.reports_dir.mkdir(parents=True, exist_ok=True)
    
    def log(self, message: str, level: str = "INFO"):
        """Structured logging for cleanup operations."""
        timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        print(f"[{timestamp}] [{level}] {message}")
    
    def create_backup(self, description: str = "code_cleanup") -> str:
        """Create a backup of the current codebase."""
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        backup_name = f"{description}_{timestamp}"
        backup_path = self.backup_dir / backup_name
        
        self.log(f"Creating backup: {backup_name}")
        
        # Copy Python files to backup
        python_files = []
        for pattern in ['modules/**/*.py', 'scripts/**/*.py', 'tests/**/*.py', 'installer/**/*.py']:
            python_files.extend(self.project_root.glob(pattern))
        
        backup_path.mkdir(parents=True, exist_ok=True)
        
        for file_path in python_files:
            rel_path = file_path.relative_to(self.project_root)
            backup_file = backup_path / rel_path
            backup_file.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(file_path, backup_file)
        
        # Save backup metadata
        metadata = {
            'timestamp': timestamp,
            'description': description,
            'files_backed_up': len(python_files),
            'backup_path': str(backup_path)
        }
        
        with open(backup_path / "backup_metadata.json", 'w') as f:
            json.dump(metadata, f, indent=2)
        
        self.log(f"Backup created: {backup_path} ({len(python_files)} files)")
        return backup_name
    
    def run_tool(self, tool: str, args: List[str], check: bool = True) -> subprocess.CompletedProcess:
        """Run a code quality tool safely."""
        cmd = self.tools[tool].split() + args
        
        try:
            result = subprocess.run(
                cmd, 
                capture_output=True, 
                text=True, 
                cwd=self.project_root,
                check=check
            )
            return result
        except subprocess.CalledProcessError as e:
            self.log(f"Tool {tool} failed: {e.stderr}", "ERROR")
            return e
        except FileNotFoundError:
            self.log(f"Tool {tool} not found. Please install it first.", "ERROR")
            return None
    
    def analyze_code_quality(self) -> Dict[str, Any]:
        """Analyze code quality without making changes."""
        self.log("Analyzing code quality...")
        
        analysis = {
            'timestamp': datetime.now().isoformat(),
            'tools': {},
            'summary': {}
        }
        
        # Run each tool for analysis
        for tool in ['black', 'isort', 'flake8', 'pycodestyle']:
            self.log(f"Running {tool} analysis...")
            
            if tool == 'black':
                result = self.run_tool(tool, ['--check', '--diff', 'modules/', 'scripts/', 'tests/', 'installer/'], check=False)
                analysis['tools'][tool] = {
                    'status': 'passed' if result.returncode == 0 else 'needs_formatting',
                    'output': result.stdout,
                    'errors': result.stderr
                }
            elif tool == 'isort':
                result = self.run_tool(tool, ['--check-only', '--diff', 'modules/', 'scripts/', 'tests/', 'installer/'], check=False)
                analysis['tools'][tool] = {
                    'status': 'passed' if result.returncode == 0 else 'needs_sorting',
                    'output': result.stdout,
                    'errors': result.stderr
                }
            else:  # flake8, pycodestyle
                result = self.run_tool(tool, ['--max-line-length=120', 'modules/', 'scripts/', 'tests/', 'installer/'], check=False)
                issues = result.stdout.strip().split('\n') if result.stdout.strip() else []
                analysis['tools'][tool] = {
                    'status': 'passed' if result.returncode == 0 else 'has_issues',
                    'issue_count': len(issues),
                    'issues': issues[:10],  # First 10 issues
                    'errors': result.stderr
                }
        
        # Generate summary
        total_issues = 0
        for tool, data in analysis['tools'].items():
            if 'issue_count' in data:
                total_issues += data['issue_count']
        
        analysis['summary'] = {
            'total_issues': total_issues,
            'tools_status': {tool: data['status'] for tool, data in analysis['tools'].items()},
            'needs_attention': total_issues > 0
        }
        
        return analysis
    
    def apply_safe_formatting(self) -> bool:
        """Apply safe formatting using black and isort."""
        self.log("Applying safe formatting...")
        
        # Step 1: Apply isort (import sorting)
        self.log("Sorting imports with isort...")
        result = self.run_tool('isort', [
            '--profile', 'black',
            '--line-length', '120',
            'modules/', 'scripts/', 'tests/', 'installer/'
        ], check=False)
        
        if result.returncode != 0:
            self.log(f"isort failed: {result.stderr}", "ERROR")
            return False
        
        # Step 2: Apply black formatting
        self.log("Applying black formatting...")
        result = self.run_tool('black', [
            '--line-length', '120',
            '--skip-string-normalization',
            'modules/', 'scripts/', 'tests/', 'installer/'
        ], check=False)
        
        if result.returncode != 0:
            self.log(f"black failed: {result.stderr}", "ERROR")
            return False
        
        self.log("Safe formatting applied successfully")
        return True
    
    def run_linting_checks(self) -> Dict[str, Any]:
        """Run comprehensive linting checks."""
        self.log("Running linting checks...")
        
        lint_results = {}
        
        # Run flake8
        self.log("Running flake8...")
        result = self.run_tool('flake8', [
            '--max-line-length=120',
            '--exclude=.git,__pycache__,*.pyc,.venv,venv',
            'modules/', 'scripts/', 'tests/', 'installer/'
        ], check=False)
        
        flake8_issues = result.stdout.strip().split('\n') if result.stdout.strip() else []
        lint_results['flake8'] = {
            'issue_count': len(flake8_issues),
            'issues': flake8_issues,
            'status': 'passed' if result.returncode == 0 else 'has_issues'
        }
        
        # Run pycodestyle
        self.log("Running pycodestyle...")
        result = self.run_tool('pycodestyle', [
            '--max-line-length=120',
            'modules/', 'scripts/', 'tests/', 'installer/'
        ], check=False)
        
        pycodestyle_issues = result.stdout.strip().split('\n') if result.stdout.strip() else []
        lint_results['pycodestyle'] = {
            'issue_count': len(pycodestyle_issues),
            'issues': pycodestyle_issues,
            'status': 'passed' if result.returncode == 0 else 'has_issues'
        }
        
        return lint_results
    
    def apply_safe_fixes(self) -> bool:
        """Apply safe fixes that won't break functionality."""
        self.log("Applying safe fixes...")
        
        # Only apply formatting - no automatic fixes that could break code
        return self.apply_safe_formatting()
    
    def generate_report(self, analysis: Dict[str, Any], lint_results: Dict[str, Any]) -> str:
        """Generate a comprehensive quality report."""
        report_path = self.reports_dir / f"code_quality_report_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json"
        
        report = {
            'timestamp': datetime.now().isoformat(),
            'analysis': analysis,
            'lint_results': lint_results,
            'summary': {
                'total_issues': analysis['summary']['total_issues'],
                'formatting_status': analysis['tools']['black']['status'],
                'import_sorting_status': analysis['tools']['isort']['status'],
                'linting_status': {
                    'flake8': lint_results['flake8']['status'],
                    'pycodestyle': lint_results['pycodestyle']['status']
                }
            }
        }
        
        with open(report_path, 'w') as f:
            json.dump(report, f, indent=2)
        
        self.log(f"Quality report generated: {report_path}")
        return str(report_path)
    
    def rollback_changes(self, backup_name: str) -> bool:
        """Rollback changes using a backup."""
        backup_path = self.backup_dir / backup_name
        
        if not backup_path.exists():
            self.log(f"Backup {backup_name} not found", "ERROR")
            return False
        
        self.log(f"Rolling back to backup: {backup_name}")
        
        # Read backup metadata
        metadata_file = backup_path / "backup_metadata.json"
        if metadata_file.exists():
            with open(metadata_file, 'r') as f:
                metadata = json.load(f)
            self.log(f"Restoring backup from {metadata['timestamp']}")
        
        # Restore files
        restored_count = 0
        for backup_file in backup_path.rglob('*.py'):
            rel_path = backup_file.relative_to(backup_path)
            target_file = self.project_root / rel_path
            
            if target_file.exists():
                shutil.copy2(backup_file, target_file)
                restored_count += 1
        
        self.log(f"Restored {restored_count} files from backup")
        return True
    
    def list_backups(self) -> List[Dict[str, Any]]:
        """List available backups."""
        backups = []
        
        for backup_dir in self.backup_dir.iterdir():
            if backup_dir.is_dir():
                metadata_file = backup_dir / "backup_metadata.json"
                if metadata_file.exists():
                    with open(metadata_file, 'r') as f:
                        metadata = json.load(f)
                    backups.append(metadata)
        
        return sorted(backups, key=lambda x: x['timestamp'], reverse=True)

def main():
    parser = argparse.ArgumentParser(description='Production Code Cleanup System')
    parser.add_argument('command', choices=['analyze', 'format', 'lint', 'fix', 'full', 'report', 'rollback', 'list-backups'],
                       help='Command to execute')
    parser.add_argument('--backup-name', help='Backup name for rollback')
    parser.add_argument('--description', default='code_cleanup', help='Description for backup')
    
    args = parser.parse_args()
    
    cleanup = ProductionCodeCleanup()
    
    if args.command == 'analyze':
        analysis = cleanup.analyze_code_quality()
        print(f"\nCode Quality Analysis:")
        print(f"Total Issues: {analysis['summary']['total_issues']}")
        for tool, status in analysis['summary']['tools_status'].items():
            print(f"{tool}: {status}")
    
    elif args.command == 'format':
        backup_name = cleanup.create_backup(f"{args.description}_before_format")
        if cleanup.apply_safe_formatting():
            cleanup.log("Formatting completed successfully")
        else:
            cleanup.log("Formatting failed", "ERROR")
    
    elif args.command == 'lint':
        lint_results = cleanup.run_linting_checks()
        print(f"\nLinting Results:")
        for tool, data in lint_results.items():
            print(f"{tool}: {data['issue_count']} issues ({data['status']})")
    
    elif args.command == 'fix':
        backup_name = cleanup.create_backup(f"{args.description}_before_fix")
        if cleanup.apply_safe_fixes():
            cleanup.log("Safe fixes applied successfully")
        else:
            cleanup.log("Safe fixes failed", "ERROR")
    
    elif args.command == 'full':
        backup_name = cleanup.create_backup(f"{args.description}_before_full_cleanup")
        
        # Step 1: Format
        if not cleanup.apply_safe_formatting():
            cleanup.log("Formatting failed, stopping", "ERROR")
            return
        
        # Step 2: Analyze
        analysis = cleanup.analyze_code_quality()
        lint_results = cleanup.run_linting_checks()
        
        # Step 3: Generate report
        report_path = cleanup.generate_report(analysis, lint_results)
        
        cleanup.log(f"Full cleanup completed. Report: {report_path}")
    
    elif args.command == 'report':
        analysis = cleanup.analyze_code_quality()
        lint_results = cleanup.run_linting_checks()
        report_path = cleanup.generate_report(analysis, lint_results)
        print(f"Report generated: {report_path}")
    
    elif args.command == 'rollback':
        if not args.backup_name:
            print("Available backups:")
            backups = cleanup.list_backups()
            for backup in backups:
                print(f"  {backup['backup_name']} - {backup['description']} ({backup['timestamp']})")
        else:
            if cleanup.rollback_changes(args.backup_name):
                cleanup.log("Rollback completed successfully")
            else:
                cleanup.log("Rollback failed", "ERROR")
    
    elif args.command == 'list-backups':
        backups = cleanup.list_backups()
        print("Available backups:")
        for backup in backups:
            print(f"  {backup['backup_name']} - {backup['description']} ({backup['timestamp']})")

if __name__ == "__main__":
    main()
