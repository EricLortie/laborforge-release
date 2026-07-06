#!/usr/bin/env python3
import sys
from pathlib import Path


# ─── Make sure our project root is on sys.path ──────────────────────────
# When you run "python scripts/init_db.py", sys.path[0] == ".../scripts"
# We need to insert the parent directory (the project root) so that
# "import modules.database" will work.
SCRIPT_DIR   = Path(__file__).parent.resolve()
PROJECT_ROOT = SCRIPT_DIR.parent
sys.path.insert(0, str(PROJECT_ROOT))

# ─── Now import and initialize ──────────────────────────────────────────
from modules.database import init_db, APP_DB_PATH

if __name__ == "__main__":
    init_db()
    print(f"Initialized unified DB at {APP_DB_PATH}")
