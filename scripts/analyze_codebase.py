#!/usr/bin/env python3
"""
Codebase Analysis Script

Runs comprehensive static analysis of the LaborForge codebase and generates
documentation that can be used by developers and AI agents.

Usage:
    python scripts/analyze_codebase.py [options]

Options:
    --output-dir PATH    Output directory for documentation (default: docs/generated)
    --json-only          Only generate JSON summary, skip markdown
    --skip-frontend      Skip TypeScript/React analysis
    --skip-backend       Skip Python analysis
    --verbose            Enable verbose logging
    --quiet              Minimal output
    --progress           Enable detailed progress output (for streaming)
    --quick              Skip time-consuming complexity metrics (radon)
"""

import sys
import argparse
import logging
from pathlib import Path
from datetime import datetime

# Add project root to path
project_root = Path(__file__).parent.parent
sys.path.insert(0, str(project_root))


def setup_logging(verbose: bool = False, quiet: bool = False):
    """Configure logging based on verbosity settings."""
    if quiet:
        level = logging.WARNING
    elif verbose:
        level = logging.DEBUG
    else:
        level = logging.INFO
    
    logging.basicConfig(
        level=level,
        format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
        datefmt='%H:%M:%S'
    )


def print_banner():
    """Print the analysis banner."""
    print("=" * 60)
    print("       LABORFORGE CODEBASE ANALYSIS")
    print("=" * 60)
    print(f"Started: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    print(flush=True)


def progress_print(msg: str, progress_enabled: bool = True):
    """Print progress message if progress is enabled."""
    if progress_enabled:
        print(msg, flush=True)


def print_summary(analysis):
    """Print analysis summary to console."""
    print("\n" + "=" * 60)
    print("ANALYSIS SUMMARY")
    print("=" * 60)
    
    print(f"\nFiles Analyzed:")
    print(f"  Total Files: {analysis.scan_result.total_files}")
    print(f"  Python Files: {analysis.total_python_files}")
    print(f"  TypeScript Files: {analysis.total_typescript_files}")
    print(f"  Total Lines of Code: {analysis.total_lines_of_code:,}")
    
    print(f"\nCode Quality Metrics:")
    print(f"  Avg Cyclomatic Complexity: {analysis.avg_complexity:.2f}")
    print(f"  Avg Maintainability Index: {analysis.avg_maintainability:.1f}")
    
    print(f"\nArchitecture:")
    print(f"  Providers: {len(analysis.providers)}")
    print(f"  API Endpoints: {len(analysis.api_endpoints)}")
    print(f"  Database Models: {len(analysis.database_models)}")
    print(f"  React Components: {len(analysis.react_components)}")
    
    print(f"\nQuality Issues:")
    print(f"  High Complexity Files: {len(analysis.high_complexity_files)}")
    print(f"  Low Coverage Files: {len(analysis.low_coverage_files)}")
    
    print(f"\nModules Analyzed: {len(analysis.modules)}")
    for name, module in sorted(analysis.modules.items()):
        print(f"  - {name}: {module.total_files} files, {module.total_lines:,} lines")
    
    print(flush=True)


def main():
    parser = argparse.ArgumentParser(
        description='Analyze LaborForge codebase and generate documentation'
    )
    parser.add_argument(
        '--output-dir',
        type=Path,
        default=project_root / 'docs' / 'generated',
        help='Output directory for documentation'
    )
    parser.add_argument(
        '--json-only',
        action='store_true',
        help='Only generate JSON summary'
    )
    parser.add_argument(
        '--skip-frontend',
        action='store_true',
        help='Skip TypeScript/React analysis'
    )
    parser.add_argument(
        '--skip-backend',
        action='store_true',
        help='Skip Python analysis'
    )
    parser.add_argument(
        '--verbose', '-v',
        action='store_true',
        help='Enable verbose logging'
    )
    parser.add_argument(
        '--quiet', '-q',
        action='store_true',
        help='Minimal output'
    )
    parser.add_argument(
        '--progress', '-p',
        action='store_true',
        help='Enable detailed progress output (for streaming)'
    )
    parser.add_argument(
        '--quick',
        action='store_true',
        help='Skip time-consuming complexity metrics (radon) for faster analysis'
    )
    parser.add_argument(
        '--single-module',
        type=str,
        default=None,
        help='Analyze only a single module (e.g., "modules/api" or "frontend/src/components")'
    )
    
    args = parser.parse_args()
    
    setup_logging(args.verbose, args.quiet)
    
    if not args.quiet:
        print_banner()
    
    # Import analyzers
    try:
        from modules.analysis import CodebaseAnalyzer, DocumentationGenerator
    except ImportError as e:
        print(f"Error: Failed to import analysis modules: {e}")
        print("Make sure you're running from the project root directory.")
        sys.exit(1)
    
    # Determine what we're analyzing
    analyzing_parts = []
    if not args.skip_backend:
        analyzing_parts.append("Python")
    if not args.skip_frontend:
        analyzing_parts.append("TypeScript")
    
    progress_print(f"\n[1/5] Initializing analyzer...", args.progress)
    progress_print(f"      Analyzing: {' + '.join(analyzing_parts)}", args.progress)
    if args.single_module:
        progress_print(f"      Target: {args.single_module} (single module)", args.progress)
    if args.quick:
        progress_print(f"      Mode: Quick (skipping complexity metrics)", args.progress)
    else:
        progress_print(f"      Mode: Full (including complexity metrics)", args.progress)
    
    # Run analysis
    analyzer = CodebaseAnalyzer(root_path=project_root)
    
    progress_print(f"\n[2/5] Scanning codebase for files...", args.progress)
    
    analysis = analyzer.analyze_all(
        include_python=not args.skip_backend,
        include_typescript=not args.skip_frontend,
        parallel=True,
        progress=args.progress,
        quick_mode=args.quick,
        single_module=args.single_module
    )
    
    if not args.quiet:
        print_summary(analysis)
    
    # Generate documentation
    progress_print(f"\n[5/5] Generating documentation in {args.output_dir}...", args.progress)
    
    generator = DocumentationGenerator(output_dir=args.output_dir)
    
    if args.json_only:
        # Only generate JSON
        json_path = args.output_dir / 'summary.json'
        args.output_dir.mkdir(parents=True, exist_ok=True)
        
        import json
        summary = analyzer.get_summary(analysis)
        json_path.write_text(json.dumps(summary, indent=2, default=str))
        progress_print(f"      JSON summary written to: {json_path}", args.progress)
    else:
        # Generate all documentation
        generated_files = generator.generate_all(analysis)
        
        progress_print(f"\n      Generated {len(generated_files)} files:", args.progress)
        for name, path in sorted(generated_files.items()):
            progress_print(f"        - {path.relative_to(project_root)}", args.progress)
    
    print("\n" + "=" * 60)
    print("Analysis complete!")
    elapsed = (datetime.now() - datetime.fromisoformat(analysis.analysis_timestamp)).total_seconds()
    print(f"Total time: {elapsed:.1f} seconds")
    print("=" * 60, flush=True)
    
    return 0


if __name__ == '__main__':
    sys.exit(main())
