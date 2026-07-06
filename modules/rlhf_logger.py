"""
RLHF Logger: record human approval signals.
"""
import json
from datetime import datetime, timezone

SIGNALS_PATH = "data/rlhf_signals.json"

def log_signal(agent_id, task_type, approved, user_id=None, ecosystem_id=None):
    ts = datetime.now(timezone.utc).isoformat()
    entry = {"agent_id": agent_id, "task_type": task_type, "approved": approved, "timestamp": ts}
    if user_id is not None:
        entry["user_id"] = user_id
    if ecosystem_id is not None:
        entry["ecosystem_id"] = ecosystem_id
    with open(SIGNALS_PATH, 'r+') as f:
        data = json.load(f)
        data.append(entry)
        f.seek(0); json.dump(data, f, indent=2)
