import argparse
import base64
from typing import List


def _decode_b64(value_b64: str) -> str:
    try:
        raw = base64.b64decode(value_b64.encode("ascii"))
        return raw.decode("utf-8")
    except Exception as e:
        raise ValueError(f"Failed to decode base64 secret: {e}") from e


def _parse_ecosystem_ids(raw: str) -> List[int]:
    ids: List[int] = []
    for part in (raw or "").split(","):
        s = part.strip()
        if not s:
            continue
        ids.append(int(s))
    if not ids:
        raise ValueError("No ecosystem ids provided")
    return ids


def main() -> int:
    parser = argparse.ArgumentParser(description="Configure Gmail SMTP + IMAP polling for one or more ecosystems.")
    parser.add_argument("--ecosystem-ids", required=True, help="Comma-separated ecosystem IDs (e.g. 1,2)")
    parser.add_argument("--from-address", required=True, help="From address / Gmail account email")
    parser.add_argument("--from-name", default="LaborForge", help="From display name (default: LaborForge)")
    parser.add_argument("--gmail-app-password-b64", required=True, help="Gmail app password (base64)")
    parser.add_argument("--enable-inbound", action="store_true", help="Enable inbound IMAP polling (supports_inbound=true)")
    parser.add_argument("--polling-interval", type=int, default=60, help="IMAP polling interval in seconds (default: 60)")
    args = parser.parse_args()

    ecosystem_ids = _parse_ecosystem_ids(args.ecosystem_ids)
    from_address = (args.from_address or "").strip().lower()
    if not from_address:
        raise ValueError("from address is required")
    app_password = _decode_b64(args.gmail_app_password_b64)

    smtp_config = {
        "smtp_host": "smtp.gmail.com",
        "smtp_port": 587,
        "smtp_user": from_address,
        "smtp_password": app_password,
        "use_tls": True,
        "use_ssl": False,
        "from_address": from_address,
        "from_name": args.from_name,
        "timeout": 30,
    }

    inbound_config = None
    if args.enable_inbound:
        inbound_config = {
            "method": "imap",
            "imap_host": "imap.gmail.com",
            "imap_port": 993,
            "imap_username": from_address,
            "imap_password": app_password,
            "use_ssl": True,
            "polling_interval": int(args.polling_interval),
        }

    from modules.database import SessionLocal
    from modules.models import EmailProvider

    db = SessionLocal()
    try:
        for ecosystem_id in ecosystem_ids:
            # Prefer an existing SMTP provider row if present.
            existing = db.query(EmailProvider).filter(
                EmailProvider.ecosystem_id == ecosystem_id,
                EmailProvider.provider_name == "smtp",
            ).order_by(EmailProvider.id.desc()).first()

            if not existing:
                existing = EmailProvider(
                    ecosystem_id=ecosystem_id,
                    provider_name="smtp",
                    provider_config=smtp_config,
                    is_default=True,
                    is_active=True,
                    supports_inbound=bool(args.enable_inbound),
                    inbound_config=inbound_config,
                )
                db.add(existing)
            else:
                existing.provider_config = smtp_config
                existing.is_active = True
                existing.is_default = True
                existing.supports_inbound = bool(args.enable_inbound)
                existing.inbound_config = inbound_config

            # Ensure this is the sole default provider for ecosystem
            db.query(EmailProvider).filter(
                EmailProvider.ecosystem_id == ecosystem_id,
                EmailProvider.id != existing.id,
                EmailProvider.is_default == True,
            ).update({"is_default": False})

            db.commit()

            print(f"[OK] Configured email provider for ecosystem {ecosystem_id}: smtp.gmail.com")
            if args.enable_inbound:
                print(f"     - inbound: imap.gmail.com (interval={args.polling_interval}s)")
            else:
                print("     - inbound: disabled")

        print("")
        print("Notes:")
        print("- IMAP inbound requires Gmail App Password + IMAP enabled.")
        print("- Ensure celery-beat / scheduler is running for polling.")
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(main())


