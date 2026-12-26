import io
import re
import sqlite3
import subprocess
import sys
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from celeste import ai, config, photos, security, settings, stats
from celeste.db import SessionLocal
from celeste.main import app
from celeste.models import Astrologer, Conversation, Message, Report, User, utcnow
from test_app import BIRTH, admin_login, member, start

PROFILE = {"name": "Kabir Das", "tagline": "Calm readings", "bio": "Ten years of practice.", "specialties": ["Career"],
           "languages": ["Hindi"], "styles": ["vedic"], "experience_years": 10, "price_per_min": 25}


@pytest.fixture(scope="module", autouse=True)
def running_app():
    with TestClient(app):
        yield


@pytest.fixture(autouse=True)
def clean(monkeypatch):
    for limiter in (security.chat_limiter, security.login_limiter, security.tools_limiter):
        limiter.hits.clear()
    monkeypatch.setattr(ai, "stream_reply", lambda messages: iter(["Reply"]))
    yield
    with SessionLocal() as db:
        settings.save(db, settings.DEFAULTS)


def one(model, **by):
    with SessionLocal() as db:
        return db.query(model).filter_by(**by).one_or_none()


def uid(c) -> int:
    return one(User, email=c.email).id


@pytest.fixture
def boss():
    c = member("Boss")
    with SessionLocal() as db:
        db.query(User).filter_by(email=c.email).one().is_admin = True
        db.commit()
    return admin_login(c)


def picture(size=(900, 600), fmt="JPEG", **save) -> bytes:
    out = io.BytesIO()
    Image.new("RGB", size, "#6b3fd4").save(out, fmt, **save)
    return out.getvalue()


def test_every_admin_address_needs_an_admin(boss):
    routes = [r for r in app.routes if getattr(r, "path", "").startswith("/admin")]
    if not routes:  # newer FastAPI keeps included routers nested
        from celeste.routes import admin
        routes = [r for r in admin.router.routes]
    assert len(routes) >= 20
    normal, guest = member(), TestClient(app, follow_redirects=False)
    for r in routes:
        path = re.sub(r"\{action\}", "delete", re.sub(r"\{\w+_id\}", "1", r.path))
        for method in r.methods:
            for c in (normal, guest):
                r_ = c.request(method, path)
                assert r_.status_code == 303 and r_.headers["location"].startswith("/admin/login?next=/admin"), (method, path)


@pytest.mark.parametrize("path", ["", "?days=7", "?days=90", "/users", "/users?q=boss&show=admins", "/users?show=suspended", "/users?show=astrologers",
                                  "/astrologers", "/astrologers?status=pending&kind=human", "/astrologers/1", "/astrologers/new",
                                  "/astrologers/new?kind=ai", "/chats", "/chats?status=ended&kind=ai", "/reports", "/reports?closed=true", "/settings", "/log"])
def test_admin_pages_open(boss, path):
    start(boss, "celeste")
    assert boss.get("/admin" + path).status_code == 200


def test_search_is_literal(boss):
    member("Percy 100%")
    assert "Percy 100%" in boss.get("/admin/users", params={"q": "100%"}).text
    assert "Nobody matches" in boss.get("/admin/users", params={"q": "b_ss%"}).text


# ---------- Users ----------

def test_edit_user_and_personal_limit(boss):
    c = member("Old Name")
    url, form = f"/admin/users/{uid(c)}", {"name": "New Name", "email": c.email, "ai_limit": "1"}
    assert boss.post(url, data=form | {"email": boss.email}).status_code == 422
    assert boss.post(url, data=form | {"ai_limit": "lots"}).status_code == 422
    assert boss.post(url, data=form).status_code == 303
    cid = start(c, "celeste")
    codes = [c.post(f"/api/conversations/{cid}/messages", json={"content": "Hi"}).status_code for _ in range(2)]
    assert codes == [200, 429]
    assert "Edited account" in boss.get("/admin/log").text


def test_admins_cant_lock_themselves_out(boss):
    me = f"/admin/users/{uid(boss)}"
    assert boss.post(me, data={"name": "Boss", "email": boss.email}).status_code == 303 and one(User, email=boss.email).is_admin
    with SessionLocal() as db:
        db.query(User).filter_by(email=boss.email).one().is_owner = True
        db.commit()
    assert boss.post(me, data={"name": "Boss", "email": boss.email}).status_code == 422  # an owner without the admin box
    assert boss.post(me + "/suspend").status_code == boss.post(me + "/delete").status_code == 400
    assert boss.get("/admin").status_code == 200


def test_admin_login_page(boss):
    guest, normal = TestClient(app, follow_redirects=False), member()
    login = lambda email, password="correct horse": guest.post("/admin/login", data={"email": email, "password": password, "next": "/admin/users"})
    assert "Celeste <span>Admin</span>" in guest.get("/admin/login").text
    assert login(boss.email, "wrong").status_code == 401
    assert login(normal.email).status_code == 403 and not guest.cookies
    assert login(boss.email).headers["location"] == "/admin/users" and guest.get("/admin/users").status_code == 200
    assert guest.get("/admin/login").headers["location"] == "/admin"


def test_owner_cant_use_the_website():
    c = member("Olive")
    with SessionLocal() as db:
        o = db.query(User).filter_by(email=c.email).one()
        o.is_admin = o.is_owner = True
        db.commit()
    assert c.get("/account").status_code == 303  # an existing website login stops working
    r = c.post("/login", data={"email": c.email, "password": "correct horse"})
    assert r.status_code == 403 and "owner account can&#39;t log in on the website" in r.text
    assert c.post("/login", data={"email": c.email, "password": "wrong"}).status_code == 401  # says nothing without the password
    admin_login(c)
    assert c.get("/admin").status_code == 200 and c.get("/account").status_code == 303
    assert "Log in" in c.get("/").text
    r = c.post("/admin/astrologers/new", data=PROFILE | {"email": c.email})
    assert r.status_code == 422 and "can&#39;t answer chats" in r.text


def test_website_and_admin_logins_are_separate(boss):
    site, admin = boss.cookies.get(security.COOKIE), boss.cookies.get(security.ADMIN_COOKIE)
    swapped = TestClient(app, follow_redirects=False, cookies={security.COOKIE: admin, security.ADMIN_COOKIE: site})
    assert swapped.get("/admin").status_code == swapped.get("/account").status_code == 303  # neither opens the other
    assert boss.post("/logout").status_code == 303
    assert boss.get("/account").status_code == 303 and boss.get("/admin").status_code == 200


def test_admin_is_separate_from_the_website(boss):
    assert 'href="/admin' not in boss.get("/").text + boss.get("/account").text
    r = boss.get("/admin")
    assert "/static/css/app.css" not in r.text and "/static/admin/admin.css" in r.text
    assert "noindex" in r.text and r.headers["cache-control"] == "no-store"
    missing = boss.get("/admin/users/99999")
    assert missing.status_code == 404 and "/static/admin/admin.css" in missing.text
    assert boss.post("/admin/logout").headers["location"] == "/admin/login"
    assert boss.get("/admin").status_code == 303 and boss.get("/account").status_code == 200


def test_only_the_owner_manages_admins(boss):
    owner, helper, c = member("Owner"), member("Helper"), member()
    with SessionLocal() as db:
        o = db.query(User).filter_by(email=owner.email).one()
        o.is_admin = o.is_owner = True
        db.commit()
    admin_login(owner)
    form = lambda p, **more: {"name": "Changed", "email": p.email} | more
    # The owner makes someone an admin.
    owner.post(f"/admin/users/{uid(helper)}", data=form(helper, is_admin="true"))
    admin_login(helper)
    assert helper.get("/admin").status_code == 200
    # That admin manages ordinary people, but not the owner, other admins, or who is an admin.
    for target in (owner, boss):
        url = f"/admin/users/{uid(target)}"
        assert "Only the owner can change" in helper.get(url).text
        for path in ("", "/reset", "/suspend", "/delete"):
            assert helper.post(url + path, data=form(target)).status_code == 403
    assert helper.post(f"/admin/users/{uid(c)}", data=form(c, is_admin="true")).status_code == 303
    changed = one(User, email=c.email)
    assert changed.name == "Changed" and not changed.is_admin
    assert helper.post(f"/admin/users/{uid(helper)}", data=form(helper)).status_code == 303 and helper.get("/admin").status_code == 200
    # The owner can take it away again.
    owner.post(f"/admin/users/{uid(helper)}", data=form(helper))
    assert helper.get("/admin").status_code == 303


def test_suspend_and_restore(boss):
    c = member()
    boss.post(f"/admin/users/{uid(c)}/suspend")
    assert c.get("/account").status_code == 303
    login = lambda: c.post("/login", data={"email": c.email, "password": "correct horse"})
    assert login().status_code == 403
    boss.post(f"/admin/users/{uid(c)}/restore")
    assert login().status_code == 303


def test_password_link_works_once(boss):
    c = member()
    link = re.search(r"/reset/[\w-]+", boss.post(f"/admin/users/{uid(c)}/reset").text)[0]
    guest = TestClient(app, follow_redirects=False)
    assert guest.get(link).status_code == 200 and guest.post(link, data={"password": "short"}).status_code == 422
    assert guest.post(link, data={"password": "a new password"}).status_code == 303
    assert guest.get(link).status_code == guest.post(link, data={"password": "another one"}).status_code == 404
    assert c.get("/account").status_code == 303  # old sessions ended
    assert guest.post("/login", data={"email": c.email, "password": "a new password"}).status_code == 303
    assert link.rsplit("/", 1)[1] not in boss.get("/admin/log").text


def test_delete_user_removes_everything(boss):
    c = member()
    c.post("/account", data=BIRTH)
    cid, user_id = start(c, "celeste"), uid(c)
    c.post(f"/api/conversations/{cid}/messages", json={"content": "secret"})
    c.post(f"/chat/{cid}/report", data={"reason": "Something else"})
    assert boss.post(f"/admin/users/{user_id}/delete").status_code == 303
    assert not one(User, id=user_id) and not one(Conversation, id=cid)
    with SessionLocal() as db:
        assert db.query(Message).filter_by(conversation_id=cid).count() == db.query(Report).filter_by(conversation_id=cid).count() == 0


# ---------- Astrologers ----------

def test_add_edit_delete_human_astrologer(boss):
    r = boss.post("/admin/astrologers/new", data=PROFILE | {"email": "Kabir@New.example"}, files={"photo": ("me.jpg", picture(), "image/jpeg")})
    link = re.search(r"/reset/[\w-]+", r.text)[0]
    a = one(Astrologer, name="Kabir Das")
    assert a.status == "approved" and one(User, email="kabir@new.example").id == a.user_id
    shown = boss.get(f"/photos/{a.photo}")
    assert shown.status_code == 200 and Image.open(io.BytesIO(shown.content)).size == (512, 512)
    assert boss.post("/admin/astrologers/new", data=PROFILE | {"email": "kabir@new.example"}).status_code == 422

    # They choose a password with the link and reach their desk.
    pro = TestClient(app, follow_redirects=False)
    pro.post(link, data={"password": "kabirs password"})
    pro.post("/login", data={"email": "kabir@new.example", "password": "kabirs password"})
    assert "Kabir Das" in pro.get("/desk").text

    url = f"/admin/astrologers/{a.id}"
    assert boss.post(url, data=PROFILE | {"tagline": ""}).status_code == 422
    assert one(Astrologer, id=a.id).tagline == "Calm readings"
    assert boss.post(url, data=PROFILE | {"tagline": "Even calmer", "remove_photo": "true"}).status_code == 303
    edited = one(Astrologer, id=a.id)
    assert edited.tagline == "Even calmer" and not edited.photo and not (photos.FOLDER / a.photo).exists()

    assert boss.post(url + "/delete").headers["location"].endswith("done=deleted")
    assert not one(Astrologer, id=a.id) and one(User, email="kabir@new.example")
    assert pro.get("/desk").headers["location"] == "/apply"


def test_ai_astrologer_with_history_is_hidden_not_lost(boss):
    ai_form = PROFILE | {"kind": "ai", "name": "Tara", "symbol": "★"}
    assert boss.post("/admin/astrologers/new", data=ai_form).status_code == 422  # needs a personality
    assert boss.post("/admin/astrologers/new", data=ai_form | {"persona": "You are brief."}).status_code == 303
    tara, c = one(Astrologer, name="Tara"), member()
    cid = start(c, tara.slug)
    assert c.post(f"/api/conversations/{cid}/messages", json={"content": "Hi"}).text == "Reply"
    assert boss.post(f"/admin/astrologers/{tara.id}/delete").headers["location"].endswith("done=hidden")
    assert c.get(f"/astrologers/{tara.slug}").status_code == 404 and "Reply" in c.get(f"/chat/{cid}").text
    assert c.post(f"/api/conversations/{cid}/messages", json={"content": "Hi"}).status_code == 409
    assert boss.get(f"/admin/astrologers/{tara.id}").status_code == 200
    boss.post(f"/admin/astrologers/{tara.id}/status", data={"status": "approved"})
    assert c.get(f"/astrologers/{tara.slug}").status_code == 200


def test_edits_and_deletions_survive_a_restart(boss):
    anika, luna = one(Astrologer, slug="anika"), one(Astrologer, slug="luna")
    form = {"name": "Anika", "tagline": "Edited by admin", "bio": anika.bio, "specialties": anika.specialties, "languages": anika.languages,
            "styles": anika.styles, "persona": anika.persona, "symbol": anika.symbol}
    boss.post(f"/admin/astrologers/{anika.id}", data=form)
    boss.post(f"/admin/astrologers/{luna.id}/delete")
    with TestClient(app) as again:
        assert one(Astrologer, slug="anika").tagline == "Edited by admin"
        left = one(Astrologer, slug="luna")
        assert left is None or left.status == "removed"
        home = again.get("/")  # Luna's picture now leads to someone else
        assert home.status_code == 200 and "/astrologers/luna" not in home.text


@pytest.mark.parametrize("data,message", [(b"<svg onload=alert(1)>", "couldn&#39;t read"), (b"GIF89a" + b"0" * 50, "couldn&#39;t read"),
                                          (b"0" * 5_000_001, "larger than 5 MB")])
def test_bad_photos_are_refused(data, message):
    r = member().post("/apply", data=PROFILE, files={"photo": ("x.jpg", data, "image/jpeg")})
    assert r.status_code == 422 and message in r.text


def test_photos_lose_location_data_and_paths_are_safe():
    exif = Image.Exif()
    exif[0x010E] = "home address"
    c = member("Snap")
    c.post("/apply", data=PROFILE | {"name": "Snap Shah"}, files={"photo": ("x.jpg", picture(exif=exif), "image/jpeg")})
    raw = c.get(f"/photos/{one(Astrologer, name='Snap Shah').photo}").content
    assert b"home address" not in raw
    assert c.get("/photos/..%2Fceleste.db").status_code == c.get("/photos/celeste.db").status_code == 404


# ---------- Reports, settings, numbers ----------

def test_chats_are_only_readable_after_a_report(boss):
    c = member("Nila")
    cid = start(c, "celeste")
    c.post(f"/api/conversations/{cid}/messages", json={"content": "a private worry"})
    assert "a private worry" not in boss.get("/admin/chats").text + boss.get(f"/admin/users/{uid(c)}").text
    assert boss.get(f"/chat/{cid}").status_code == 404
    assert member().post(f"/chat/{cid}/report", data={"reason": "Something else"}).status_code == 404
    for _ in range(2):  # sending it twice makes one report
        c.post(f"/chat/{cid}/report", data={"reason": "Frightening or harmful advice", "details": "<b>scary</b>"})
    r = one(Report, conversation_id=cid)
    page = boss.get(f"/admin/reports/{r.id}").text
    assert "a private worry" in page and "<b>scary" not in page
    assert f"Read reported chat {cid}" in boss.get("/admin/log").text
    boss.post(f"/admin/reports/{r.id}/close")
    assert not one(Report, id=r.id).is_open


def test_settings_take_effect_at_once(boss):
    form = {"free_ai_messages": 1, "site_notice": "<i>Back soon</i>", "desk_notice": ""}  # both switches off
    c = member()
    cid = start(c, "celeste")
    assert boss.post("/admin/settings", data=form).status_code == 303
    home = c.get("/").text
    assert "&lt;i&gt;Back soon" in home and "0 astrologers available now" in home
    assert c.post(f"/api/conversations/{cid}/messages", json={"content": "Hi"}).status_code == 409
    assert TestClient(app).post("/register", data={"name": "x", "email": "late@x.co", "password": "12345678"}).status_code == 403
    boss.post("/admin/settings", data=form | {"ai_enabled": "true", "signups_open": "true"})
    codes = [c.post(f"/api/conversations/{cid}/messages", json={"content": "Hi"}).status_code for _ in range(2)]
    assert codes == [200, 429]


def test_overview_numbers():
    with SessionLocal() as db:
        before = stats.overview(db, 7)
        u = User(name="N", email="n@stats.example", password_hash="x")
        a = Astrologer(kind="human", slug="stat", name="Stat", status="paused")
        db.add_all([u, a])
        db.flush()
        t = utcnow() - timedelta(minutes=30)
        chats = [Conversation(user_id=u.id, astrologer_id=a.id, created_at=t, status="ended", started_at=t + timedelta(minutes=m)) for m in (2, 4)]
        chats += [Conversation(user_id=u.id, astrologer_id=a.id, created_at=t, status=s) for s in ("declined", "requested")]
        chats.append(Conversation(user_id=u.id, astrologer_id=a.id, created_at=t - timedelta(days=9), status="declined"))
        db.add_all(chats)
        db.flush()
        db.add_all([Message(conversation_id=chats[0].id, sender=s, content="x", created_at=t) for s in ("user", "user", "astrologer")])
        db.commit()
        after, mine = stats.overview(db, 7), stats.for_astrologer(db, a, 7)
    assert mine == {"requests": 4, "answered": 2, "answer_rate": 67, "wait": "3 min", "chats": 2, "people": 1, "days": 7}
    assert after["now"]["messages"] - before["now"]["messages"] == 2 and after["now"]["signups"] - before["now"]["signups"] == 1
    human = lambda o: sum(o["charts"]["messages"]["series"][1]["values"])
    assert human(after) - human(before) == 2
    for chart in after["charts"].values():
        assert len(chart["dates"]) == 7 and all(len(s["values"]) == 7 for s in chart["series"])
    assert sum(after["charts"]["signups"]["series"][0]["values"]) == after["now"]["signups"]


def test_old_database_is_upgraded_without_losing_data(tmp_path):
    db = sqlite3.connect(tmp_path / "celeste.db")
    db.executescript("""CREATE TABLE users (id INTEGER NOT NULL PRIMARY KEY, email VARCHAR(254) NOT NULL UNIQUE, name VARCHAR(80) NOT NULL,
        password_hash VARCHAR(200) NOT NULL, is_admin BOOLEAN NOT NULL, created_at DATETIME NOT NULL, birth_date VARCHAR(10) NOT NULL, birth_time VARCHAR(5) NOT NULL,
        birth_place VARCHAR(200) NOT NULL, birth_lat FLOAT, birth_lon FLOAT, birth_tz VARCHAR(64) NOT NULL, preferred_style VARCHAR(10) NOT NULL);
        INSERT INTO users VALUES (1, 'first@x.co', 'First', 'x', 0, '2026-12-20 10:00:00', '', '', '', NULL, NULL, '', 'vedic');""")
    db.close()
    import os
    env = os.environ | {"DATA_DIR": str(tmp_path)}
    made = subprocess.run([sys.executable, "-m", "celeste.make_admin", "first@x.co"], cwd=config.BASE_DIR, env=env, capture_output=True, text=True, timeout=40)
    assert "is now the owner" in made.stdout, made.stderr[-800:]
    new = subprocess.run([sys.executable, "-m", "celeste.make_admin", "New@x.co", "https://site.example/"], cwd=config.BASE_DIR, env=env, capture_output=True, text=True, timeout=40)
    assert "Created" in new.stdout and "https://site.example/reset/" in new.stdout, new.stderr[-800:]
    code = ("from fastapi.testclient import TestClient\nfrom celeste.main import app\nfrom celeste.db import SessionLocal\nfrom celeste.models import User, Astrologer\n"
            "for _ in range(2):\n  with TestClient(app) as c: assert c.get('/').status_code == 200\n"
            "db = SessionLocal(); u = db.get(User, 1); print(u.name, u.is_admin, u.is_suspended, u.ai_limit, db.query(Astrologer).count())")
    out = subprocess.run([sys.executable, "-c", code], cwd=config.BASE_DIR, env=env, capture_output=True, text=True, timeout=40)
    assert out.stdout.strip() == "First True False None 6", out.stderr[-800:]
