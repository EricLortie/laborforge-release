"""
Activate the Google SSO provider from GOOGLE_OAUTH_CLIENT_ID/SECRET.

Run inside the api container after setting the two env vars (docker/.env +
compose passthrough already wire them). Idempotent; safe to re-run after a
`lf reset`. Verifies the provider row is active and lists the callback URL
the Google client must have registered.

    docker exec laborforge-dev-api-1 python scripts/dev/activate_google_sso.py
"""
import os
import sys


def main() -> int:
    cid = (os.getenv("GOOGLE_OAUTH_CLIENT_ID") or "").strip()
    csec = (os.getenv("GOOGLE_OAUTH_CLIENT_SECRET") or "").strip()
    if not cid or not csec or "placeholder" in cid.lower():
        print("GOOGLE_OAUTH_CLIENT_ID/SECRET not set — nothing to activate. "
              "Put them in docker/.env and recreate the api container.")
        return 1

    from modules.database import SessionLocal
    from modules.seed_sso_providers import seed_sso_providers
    from modules.models import OAuthProviderConfig

    db = SessionLocal()
    try:
        seed_sso_providers(db)
        db.commit()
        row = (
            db.query(OAuthProviderConfig)
            .filter(OAuthProviderConfig.provider_name == "google")
            .first()
        )
        if not row or not getattr(row, "is_active", False):
            print("Google provider row missing or inactive after seed — check "
                  "seed_sso_providers logs.")
            return 2
        base = (os.getenv("BASE_URL") or "http://laborforge.localhost").rstrip("/")
        print("Google SSO ACTIVE.")
        print("  default callback (BASE_URL):", f"{base}/api/sso/callback/google")
        print("  NOTE: the frontend sends its own origin as redirect_uri, so the")
        print("  Google client must list the callback for whatever host you load")
        print("  the login page on (loopback http://localhost[:port] or an https")
        print("  domain — Google rejects http://*.localhost).")
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    sys.exit(main())
