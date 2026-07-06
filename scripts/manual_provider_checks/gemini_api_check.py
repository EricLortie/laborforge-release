"""
Manual smoke script: verify Gemini API connectivity using a configured ecosystem API key.

This is intentionally NOT part of the automated pytest suite.
It may make external network calls and requires valid credentials.
"""

import sys

import requests

sys.path.append(".")


def main() -> int:
    from modules.ecosystem_api_keys import ecosystem_api_key_manager
    from modules.database import SessionLocal

    db = SessionLocal()
    try:
        api_key = ecosystem_api_key_manager.get_api_key(db, 1, "gemini")
        if not api_key:
            print("No Gemini API key found for ecosystem 1")
            return 2
    finally:
        db.close()

    url = "https://generativelanguage.googleapis.com/v1beta/models"
    headers = {"Authorization": f"Bearer {api_key}"}
    response = requests.get(url, headers=headers, timeout=10)
    print(f"Status: {response.status_code}")
    print(response.text[:500])
    return 0 if response.status_code == 200 else 1


if __name__ == "__main__":
    raise SystemExit(main())


