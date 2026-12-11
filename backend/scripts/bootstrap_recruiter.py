import os

from scripts.create_recruiter import ensure_recruiter_account


def bootstrap_recruiter() -> None:
    """Create an initial recruiter account from environment variables if provided."""
    email = os.environ.get("BOOTSTRAP_RECRUITER_EMAIL", "").strip()
    password = os.environ.get("BOOTSTRAP_RECRUITER_PASSWORD", "")
    full_name = os.environ.get("BOOTSTRAP_RECRUITER_NAME", "DebugArena Recruiter").strip()

    if not email or not password:
        return

    created = ensure_recruiter_account(
        email=email,
        full_name=full_name or "DebugArena Recruiter",
        password=password,
        ignore_existing=True,
    )
    if created:
        print(f"Bootstrap recruiter created: {email.lower()}")
    else:
        print(f"Bootstrap recruiter already exists: {email.lower()}")


if __name__ == "__main__":
    bootstrap_recruiter()
