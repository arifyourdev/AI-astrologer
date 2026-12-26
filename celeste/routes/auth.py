import re

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import RedirectResponse
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .. import config, settings
from ..db import get_db
from ..models import PasswordReset, User
from ..security import (ADMIN_COOKIE, COOKIE, client_ip, current_admin, current_user, end_all_sessions, end_session, find_reset, hash_password, login_limiter, safe_next,
                        start_session, verify_password)
from ..web import render

router = APIRouter()
EMAIL = re.compile(r"[^@\s]+@[^@\s]+\.[^@\s]+")


def _logged_in(request: Request, db: Session, user: User, next_path: str, admin: bool = False) -> RedirectResponse:
    path = safe_next(next_path)
    res = RedirectResponse("/admin" if admin and not path.startswith("/admin") else path, 303)
    # SameSite=Lax keeps other sites from sending forms as the logged-in user.
    res.set_cookie(ADMIN_COOKIE if admin else COOKIE, start_session(db, user, admin), path="/admin" if admin else "/",
                   max_age=config.SESSION_DAYS * 86400, httponly=True,
                   samesite="lax", secure=request.url.scheme == "https")
    return res


@router.get("/login")
def login_page(request: Request, next: str = "/", changed: bool = False, user: User | None = Depends(current_user)):
    if user:
        return RedirectResponse(safe_next(next), 303)
    return render(request, "login.html", None, mode="login", next=safe_next(next), error=None, email="", name="", changed=changed)


@router.get("/register")
def register_page(request: Request, next: str = "/", user: User | None = Depends(current_user)):
    if user:
        return RedirectResponse(safe_next(next), 303)
    return render(request, "login.html", None, mode="register", next=safe_next(next), error=None, email="", name="")


@router.get("/admin/login")
def admin_login_page(request: Request, next: str = "/admin", changed: bool = False, user: User | None = Depends(current_admin)):
    if user:
        return RedirectResponse(safe_next(next), 303)
    return render(request, "admin/login.html", None, next=safe_next(next), error=None, email="", changed=changed)


@router.post("/admin/login")
@router.post("/login")
def login(request: Request, email: str = Form("", max_length=254), password: str = Form("", max_length=200),
          next: str = Form("/"), db: Session = Depends(get_db)):
    email = email.strip().lower()
    admin = request.url.path == "/admin/login"
    fail = lambda msg, code: render(request, "admin/login.html" if admin else "login.html", None, code, mode="login", next=safe_next(next),
                                    error=msg, email=email, name="")
    if login_limiter.blocked(f"ip:{client_ip(request)}") or login_limiter.blocked(f"email:{email}"):
        return fail("Too many attempts. Wait a minute and try again.", 429)
    user = db.query(User).filter_by(email=email).first()
    if not verify_password(password, user.password_hash if user else None):
        return fail("That email and password don't match.", 401)
    if user.is_suspended:
        return fail("This account is suspended. Contact us if you think that's a mistake.", 403)
    if admin and not user.is_admin:
        return fail("This account isn't an admin. Log in on the website instead.", 403)
    if user.is_owner and not admin:
        return fail("The owner account can't log in on the website. Use a different account here.", 403)
    return _logged_in(request, db, user, next, admin)


def _reset_template(db: Session, row: PasswordReset | None) -> str:
    return "admin/reset.html" if row and db.get(User, row.user_id).is_admin else "reset.html"


@router.get("/reset/{token}")
def reset_page(request: Request, token: str, db: Session = Depends(get_db)):
    row = find_reset(db, token)
    return render(request, _reset_template(db, row), None, 200 if row else 404, ok=row is not None, token=token, error=None)


@router.post("/reset/{token}")
def reset(request: Request, token: str, password: str = Form("", max_length=200), db: Session = Depends(get_db)):
    if login_limiter.blocked(f"reset:{client_ip(request)}"):
        return render(request, "reset.html", None, 429, ok=True, token=token, error="Too many attempts. Wait a minute and try again.")
    row = find_reset(db, token)
    if not row:
        return render(request, "reset.html", None, 404, ok=False, token=token, error=None)
    if len(password) < 8:
        return render(request, _reset_template(db, row), None, 422, ok=True, token=token, error="Use a password with at least 8 characters.")
    user = db.get(User, row.user_id)
    user.password_hash = hash_password(password)
    db.delete(row)  # works once
    end_all_sessions(db, user)
    db.commit()
    return RedirectResponse("/admin/login?changed=1" if user.is_admin else "/login?changed=1", 303)


@router.post("/register")
def register(request: Request, name: str = Form("", max_length=80), email: str = Form("", max_length=254),
             password: str = Form("", max_length=200), next: str = Form("/"), db: Session = Depends(get_db)):
    name, email = name.strip(), email.strip().lower()
    fail = lambda msg, code=422: render(request, "login.html", None, code, mode="register", next=safe_next(next),
                                        error=msg, email=email, name=name)
    if login_limiter.blocked(f"register:{client_ip(request)}"):
        return fail("Too many attempts. Wait a minute and try again.", 429)
    if not settings.get("signups_open"):
        return fail("New sign-ups are closed right now. Please check back later.", 403)
    if not name:
        return fail("Enter your name.")
    if not EMAIL.fullmatch(email):
        return fail("Enter a valid email address.")
    if len(password) < 8:
        return fail("Use a password with at least 8 characters.")
    user = User(name=name, email=email, password_hash=hash_password(password))
    db.add(user)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        return fail("There's already an account with that email. Log in instead.", 409)
    return _logged_in(request, db, user, next)


@router.post("/logout")
def logout(request: Request, db: Session = Depends(get_db)):
    if token := request.cookies.get(COOKIE):
        end_session(db, token)
    res = RedirectResponse("/", 303)
    res.delete_cookie(COOKIE)
    return res


@router.post("/admin/logout")
def admin_logout(request: Request, db: Session = Depends(get_db)):
    if token := request.cookies.get(ADMIN_COOKIE):
        end_session(db, token)
    res = RedirectResponse("/admin/login", 303)
    res.delete_cookie(ADMIN_COOKIE, path="/admin")
    return res
