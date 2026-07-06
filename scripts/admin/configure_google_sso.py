import argparse
import base64
import os
import sys
from typing import List, Optional


def _decode_b64(value_b64: str) -> str:
    try:
        raw = base64.b64decode(value_b64.encode("ascii"))
        return raw.decode("utf-8")
    except Exception as e:
        raise ValueError(f"Failed to decode base64 secret: {e}") from e


def _parse_scopes(raw: Optional[str]) -> List[str]:
    if not raw:
        return ["openid", "email", "profile"]
    parts = [p.strip() for p in raw.replace(" ", "").split(",") if p.strip()]
    return parts or ["openid", "email", "profile"]


def main() -> int:
    parser = argparse.ArgumentParser(description="Configure system-wide Google SSO (OAuth) for LaborForge.")
    parser.add_argument("--client-id", required=True, help="Google OAuth client_id")
    parser.add_argument("--client-secret-b64", required=True, help="Google OAuth client_secret (base64-encoded)")
    parser.add_argument(
        "--scopes",
        default="openid,email,profile",
        help="Comma-separated scopes (default: openid,email,profile)",
    )
    parser.add_argument(
        "--redirect-uri-template",
        default="{base_url}/api/sso/callback/{provider}",
        help="Redirect URI template stored in DB (default: {base_url}/api/sso/callback/{provider})",
    )
    parser.add_argument(
        "--activate",
        action="store_true",
        help="Mark provider active (default: active)",
    )
    parser.add_argument(
        "--deactivate",
        action="store_true",
        help="Mark provider inactive",
    )
    args = parser.parse_args()

    client_secret = _decode_b64(args.client_secret_b64)
    scopes = _parse_scopes(args.scopes)
    is_active = True
    if args.deactivate:
        is_active = False
    if args.activate:
        is_active = True

    from modules.database import SessionLocal
    from modules.models import OAuthProviderConfig
    from modules.services.credential_service import UnifiedCredentialService

    db = SessionLocal()
    try:
        # System-wide config: ecosystem_id NULL
        config = db.query(OAuthProviderConfig).filter(
            OAuthProviderConfig.ecosystem_id == None,  # noqa: E711
            OAuthProviderConfig.provider_name == "google",
        ).first()

        if not config:
            config = OAuthProviderConfig(
                ecosystem_id=None,
                provider_name="google",
                client_id=args.client_id.strip(),
                # Keep a non-sensitive placeholder in DB; real secret lives in credential service.
                client_secret="credential_service",
                is_active=is_active,
                scopes=scopes,
                redirect_uri_template=args.redirect_uri_template,
                provider_config={},
            )
            db.add(config)
        else:
            config.client_id = args.client_id.strip()
            config.is_active = is_active
            config.scopes = scopes
            config.redirect_uri_template = args.redirect_uri_template

        db.commit()
        db.refresh(config)

        # Store secret in credential service (admin ecosystem = 1)
        key = "sso:google:client_secret"
        cred = UnifiedCredentialService(db, ecosystem_id=1)
        ok = cred.provider.store_secret(
            key=key,
            value=client_secret,
            metadata={"type": "sso", "provider": "google"},
        )
        if not ok:
            raise RuntimeError("Failed to store Google SSO secret in credential service")

        base_url = (os.environ.get("BASE_URL") or os.environ.get("LABORFORGE_BASE_URL") or "").strip()
        callback = f"{base_url}/api/sso/callback/google" if base_url else "(set BASE_URL to show callback)"

        print("[OK] Google SSO configured (system-wide).")
        print(f"- provider_name: {config.provider_name}")
        print(f"- is_active: {config.is_active}")
        print(f"- scopes: {','.join(scopes)}")
        print(f"- redirect_uri_template: {config.redirect_uri_template}")
        print(f"- callback_url: {callback}")
        print("- list_providers: /api/sso/providers")
        print("- auth_start: /api/sso/auth/google")
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(main())


