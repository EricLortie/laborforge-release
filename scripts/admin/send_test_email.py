import argparse
import asyncio


async def _run(ecosystem_id: int, to_email: str, subject: str, body: str) -> int:
    from modules.database import SessionLocal
    from modules.services.email_service import EmailService

    db = SessionLocal()
    try:
        svc = EmailService(db, ecosystem_id=ecosystem_id)
        result = await svc.send_email(
            to=[to_email],
            subject=subject,
            body=body,
        )
        if not result.success:
            print("[X] Send failed")
            if result.error_message:
                print(result.error_message)
            return 2
        print("[OK] Email sent")
        if result.message_id:
            print(f"- message_id: {result.message_id}")
        return 0
    finally:
        db.close()


def main() -> int:
    parser = argparse.ArgumentParser(description="Send a test email using the configured provider for an ecosystem.")
    parser.add_argument("--ecosystem-id", type=int, required=True, help="Ecosystem ID")
    parser.add_argument("--to", required=True, help="Recipient email address")
    parser.add_argument("--subject", default="LaborForge test email", help="Subject")
    parser.add_argument(
        "--body",
        default="This is a test email sent by LaborForge.",
        help="Plain text body",
    )
    args = parser.parse_args()
    return asyncio.run(_run(args.ecosystem_id, args.to.strip(), args.subject, args.body))


if __name__ == "__main__":
    raise SystemExit(main())


