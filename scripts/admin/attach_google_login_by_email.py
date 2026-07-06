import argparse
import re
from typing import Optional


def _normalize_email(email: str) -> str:
    return (email or "").strip().lower()


def _username_from_email(email: str) -> str:
    local = email.split("@", 1)[0].strip()
    # Keep it conservative: letters, digits, underscore, dash, dot
    local = re.sub(r"[^a-zA-Z0-9_.-]+", "", local)
    return local or "user"


def _generate_unique_username(db, desired: str) -> str:
    from modules.models import User

    base = desired
    counter = 1
    cur = base
    while db.query(User).filter(User.username == cur).first():
        counter += 1
        cur = f"{base}{counter}"
    return cur


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Attach a LaborForge user to Google SSO by aligning email (match-by-email)."
    )
    parser.add_argument("--existing-email", required=True, help="Existing LaborForge user email")
    parser.add_argument("--google-email", required=True, help="Google account email to match")
    parser.add_argument(
        "--update-username",
        action="store_true",
        help="Also update username to match email local-part (with uniqueness handling).",
    )
    args = parser.parse_args()

    existing_email = _normalize_email(args.existing_email)
    google_email = _normalize_email(args.google_email)
    if not existing_email or not google_email:
        print("[X] Both --existing-email and --google-email are required.")
        return 2

    from modules.database import SessionLocal
    from modules.models import User

    db = SessionLocal()
    try:
        user = db.query(User).filter(User.email == existing_email).first()
        if not user:
            print(f"[X] No user found with email: {existing_email}")
            return 3

        if existing_email != google_email:
            collision = db.query(User).filter(User.email == google_email, User.id != user.id).first()
            if collision:
                print(f"[X] Another user already has email: {google_email} (user_id={collision.id})")
                return 4

        user.email = google_email

        if args.update_username:
            desired = _username_from_email(google_email)
            if user.username != desired:
                collision_u = db.query(User).filter(User.username == desired, User.id != user.id).first()
                if collision_u:
                    desired = _generate_unique_username(db, desired)
                user.username = desired

        db.commit()
        db.refresh(user)

        print("[OK] Updated user for Google SSO match-by-email.")
        print(f"- user_id: {user.id}")
        print(f"- email: {user.email}")
        print(f"- username: {user.username}")
        print("")
        print("Next step:")
        print("- Configure Google SSO (system-wide) if not already done.")
        print("- User can click 'Continue with Google'; on first login they will be auto-linked by email.")
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(main())


