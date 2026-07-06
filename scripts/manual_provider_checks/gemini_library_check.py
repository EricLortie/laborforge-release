"""
Manual smoke script: verify google-generativeai library integration.

This is intentionally NOT part of the automated pytest suite.
It may make external network calls and requires valid credentials.
"""

import sys

sys.path.append(".")


def main() -> int:
    from modules.ecosystem_api_keys import ecosystem_api_key_manager
    from modules.database import SessionLocal

    try:
        import google.generativeai as genai
    except Exception as e:
        print(f"google.generativeai import failed: {e}")
        return 2

    db = SessionLocal()
    try:
        api_key = ecosystem_api_key_manager.get_api_key(db, 1, "gemini")
        if not api_key:
            print("No Gemini API key found for ecosystem 1")
            return 2
    finally:
        db.close()

    genai.configure(api_key=api_key)
    models = list(genai.list_models())
    print(f"Found {len(models)} models")
    for model in models[:3]:
        print(f"- {model.name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())


