"""
Save Reset Log Script

Standalone script to save reset output as a markdown document.
Called by reset script with log content via stdin or file.

Usage:
    python modules/save_reset_log.py < reset_log.txt
    python modules/save_reset_log.py --file reset_log.txt
    echo "log content" | python modules/save_reset_log.py
"""

import sys
import argparse
from datetime import datetime, timezone
from pathlib import Path

# Add project root to path
ROOT_DIR = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT_DIR))

from modules.database import SessionLocal
from modules.services.reset_logger_service import ResetLoggerService


def main():
    parser = argparse.ArgumentParser(description="Save reset log as document")
    parser.add_argument(
        "--file",
        "-f",
        type=str,
        help="Read log content from file (otherwise reads from stdin)"
    )
    parser.add_argument(
        "--ecosystem-id",
        "-e",
        type=int,
        default=1,
        help="Ecosystem ID to save to (default: 1)"
    )
    parser.add_argument(
        "--no-metadata",
        action="store_true",
        help="Skip metadata header in markdown"
    )
    args = parser.parse_args()
    
    # Read log content
    if args.file:
        print(f"[RESET_LOG] Reading log from file: {args.file}")
        with open(args.file, 'r', encoding='utf-8') as f:
            log_content = f.read()
    else:
        print("[RESET_LOG] Reading log from stdin...")
        log_content = sys.stdin.read()
    
    if not log_content or not log_content.strip():
        print("[RESET_LOG] ERROR: No log content provided", file=sys.stderr)
        sys.exit(1)
    
    print(f"[RESET_LOG] Log content length: {len(log_content)} characters")
    print(f"[RESET_LOG] Saving to ecosystem {args.ecosystem_id}...")
    
    # Save to database
    db = SessionLocal()
    try:
        service = ResetLoggerService(db, args.ecosystem_id)
        result = service.save_reset_log_sync(
            log_content=log_content,
            reset_timestamp=datetime.now(timezone.utc),
            include_metadata=not args.no_metadata
        )
        
        if result["success"]:
            print(f"[RESET_LOG] ✅ SUCCESS: {result['message']}")
            print(f"[RESET_LOG]    - Content ID: {result['content_id']}")
            print(f"[RESET_LOG]    - RAG Task ID: {result['rag_task_id']}")
            print(f"[RESET_LOG]    - Filename: {result['filename']}")
            sys.exit(0)
        else:
            print(f"[RESET_LOG] ❌ FAILED: {result['error']}", file=sys.stderr)
            sys.exit(1)
    
    except Exception as e:
        print(f"[RESET_LOG] ❌ ERROR: {e}", file=sys.stderr)
        import traceback
        traceback.print_exc()
        sys.exit(1)
    finally:
        db.close()


if __name__ == "__main__":
    main()

