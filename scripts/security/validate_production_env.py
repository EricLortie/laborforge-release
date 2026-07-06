#!/usr/bin/env python3
"""
Validate required production environment variables and reject insecure defaults.

Usage:
    python scripts/security/validate_production_env.py --env-file docker/.env
"""

from __future__ import annotations

import argparse
import os
import sys
from typing import Dict


REQUIRED_SECRETS = {
    "AUTH_SECRET": {"CHANGE_ME", "your-secret-key", "your-secret-key-change-in-production"},
    "REFRESH_SECRET": {"CHANGE_ME_REFRESH", "your-refresh-secret"},
    "OAUTH2_CLIENT_SECRET": {"change_me_in_production", "CHANGE_ME"},
    "GUEST_SESSION_SECRET_KEY": {"dev-only-insecure-key-change-in-production"},
}


def _load_env_file(path: str) -> Dict[str, str]:
    values: Dict[str, str] = {}
    if not os.path.exists(path):
        raise FileNotFoundError(f"Env file not found: {path}")

    with open(path, "r", encoding="utf-8") as handle:
        for raw in handle:
            line = raw.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            values[key.strip()] = value.strip().strip("\"").strip("'")
    return values


def _resolve_var(name: str, env_file_values: Dict[str, str]) -> str:
    # Live env vars take precedence, then env file.
    value = os.getenv(name)
    if value is not None and value.strip():
        return value.strip()
    return (env_file_values.get(name) or "").strip()


def main() -> int:
    parser = argparse.ArgumentParser(description="Validate production env secrets")
    parser.add_argument(
        "--env-file",
        default="docker/.env",
        help="Path to .env file used for deployment",
    )
    args = parser.parse_args()

    try:
        env_file_values = _load_env_file(args.env_file)
    except Exception as exc:
        print(f"[X] Failed to read env file: {exc}", file=sys.stderr)
        return 2

    environment = _resolve_var("ENVIRONMENT", env_file_values).lower() or "production"
    if environment != "production":
        print(f"[!] ENVIRONMENT={environment!r}; skipping production-only checks.")
        return 0

    failures = []
    for var_name, banned_values in REQUIRED_SECRETS.items():
        value = _resolve_var(var_name, env_file_values)
        if not value:
            failures.append(f"{var_name} is missing")
            continue
        if value in banned_values:
            failures.append(f"{var_name} uses insecure placeholder value")
            continue
        if len(value) < 16:
            failures.append(f"{var_name} is too short (<16 chars)")

    bypass = _resolve_var("LABORFORGE_LOCAL_AUTH_BYPASS", env_file_values)
    if bypass:
        failures.append("LABORFORGE_LOCAL_AUTH_BYPASS must be unset in production")

    if failures:
        print("[X] Production environment validation failed:", file=sys.stderr)
        for failure in failures:
            print(f"  - {failure}", file=sys.stderr)
        return 2

    print("[OK] Production environment validation passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
