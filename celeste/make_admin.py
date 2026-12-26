"""Create the owner login: python -m celeste.make_admin you@example.com [https://your-site]

Creates the account if there isn't one, makes it the owner, and prints a one-time link for choosing a password.
The owner account opens only the admin app. It can't log in on the website, so use an email you don't use there.
This is a command, not a setting, because emails aren't verified yet: an "admin email" setting
would let anyone who registered that address first become admin.
"""
import re
import secrets
import sys

from .db import SessionLocal, upgrade
from .models import User
from .security import hash_password, reset_token

if __name__ == "__main__":
    if len(sys.argv) not in (2, 3) or not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", sys.argv[1].strip()):
        sys.exit("Usage: python -m celeste.make_admin EMAIL [SITE ADDRESS]")
    email = sys.argv[1].strip().lower()
    site = (sys.argv[2] if len(sys.argv) == 3 else "http://localhost:8000").rstrip("/")
    upgrade()  # the site may not have been started since an update
    with SessionLocal() as db:
        user = db.query(User).filter_by(email=email).first()
        if user and user.astrologer:
            sys.exit("That account is an astrologer, and the owner can't log in on the website. Use a different email.")
        if user:
            print(f"Found the account {email} ({user.name}, joined {user.created_at:%d %b %Y}).")
            print("If you didn't register it yourself, use the link below straight away: it logs everyone else out.")
        else:
            user = User(name="Owner", email=email, password_hash=hash_password(secrets.token_urlsafe(32)))
            db.add(user)
            db.flush()
            print(f"Created the account {email}.")
        user.is_admin = user.is_owner = True
        user.is_suspended = False
        link = f"{site}/reset/{reset_token(db, user)}"
        db.commit()
    print(f"{email} is now the owner.")
    print(f"Choose a password here (works once, for 24 hours): {link}")
    print(f"Then log in at {site}/admin/login. This account can't log in on the website.")
