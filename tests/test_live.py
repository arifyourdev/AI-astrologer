"""The human astrologer journey, on a real server with real WebSockets (every wait has a timeout)."""
import json
import socket
import threading
import time
from contextlib import contextmanager

import httpx2 as httpx
import pytest
import uvicorn
from websockets.exceptions import WebSocketException
from websockets.sync.client import connect

from celeste import security
from celeste.db import SessionLocal
from celeste.main import app
from celeste.models import Astrologer, Message, User

BIRTH = {"name": "Asha", "birth_date": "1990-08-15", "birth_time": "06:30", "birth_place": "Delhi, India", "preferred_style": "vedic"}


@pytest.fixture(scope="module")
def server():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    srv = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    thread = threading.Thread(target=srv.run, daemon=True)
    thread.start()
    deadline = time.time() + 15
    while not srv.started and time.time() < deadline:
        time.sleep(0.05)
    assert srv.started
    security.login_limiter.hits.clear()
    yield f"127.0.0.1:{port}"
    srv.should_exit = True
    thread.join(5)


class Person:
    def __init__(self, server, name):
        self.server, self.email = server, f"{name.lower()}@live.example"
        self.http = httpx.Client(base_url=f"http://{server}", timeout=10)
        assert self.post("/register", name=name, email=self.email, password="correct horse").status_code == 303

    def get(self, path):
        return self.http.get(path)

    def post(self, path, **data):
        return self.http.post(path, data=data)

    @contextmanager
    def ws(self, path, origin=None):
        cookie = f"{security.COOKIE}={self.http.cookies.get(security.COOKIE)}"
        with connect(f"ws://{self.server}{path}", origin=origin or f"http://{self.server}",
                     additional_headers={"Cookie": cookie}, open_timeout=5, close_timeout=2) as ws:
            yield Socket(ws)


class Socket:
    def __init__(self, ws):
        self.ws = ws

    def send(self, **data):
        self.ws.send(json.dumps(data))

    def get(self):
        return json.loads(self.ws.recv(timeout=5))


APPLICATION = {"name": "Kavita Rao", "tagline": "Clear readings", "bio": "Twenty years of practice.", "specialties": ["Love", "Fake topic"],
               "languages": ["Hindi"], "styles": ["vedic"], "experience_years": 20, "price_per_min": 30}


def test_from_application_to_live_chat(server):
    pro, user, stranger, boss = (Person(server, n) for n in ("Kavita", "Asha", "Eve", "Boss"))
    user.post("/account", **BIRTH)

    # Apply: not public and can't go online until approved.
    assert pro.post("/apply", **APPLICATION).headers["location"] == "/desk"
    with SessionLocal() as db:
        a = db.query(Astrologer).filter_by(name="Kavita Rao").one()
        a_id, slug = a.id, a.slug
        assert a.status == "pending" and a.specialties == ["Love"]
    assert user.get(f"/astrologers/{slug}").status_code == 404
    assert pro.post("/desk/online", online="true").status_code == 403

    # Only an admin can approve.
    assert boss.get("/admin").headers["location"] == "/admin/login?next=/admin"
    assert pro.post(f"/admin/astrologers/{a_id}/status", status="approved").headers["location"].startswith("/admin/login")
    with SessionLocal() as db:
        db.query(User).filter_by(email=boss.email).one().is_admin = True
        db.commit()
    assert boss.post("/admin/login", email=boss.email, password="correct horse").status_code == 303
    assert "Kavita Rao" in boss.get("/admin/astrologers").text
    assert boss.post(f"/admin/astrologers/{a_id}/status", status="approved").status_code == 303

    # Offline: no chat. Online: the request reaches the desk.
    start = lambda who: who.post("/chat/start", slug=slug).headers["location"]
    assert start(user).endswith("notice=offline")
    assert pro.post("/desk/online", online="true").status_code == 303
    assert start(pro).endswith("notice=self")
    with pro.ws("/ws/desk") as desk:
        time.sleep(0.2)  # let the server register the connection
        chat = start(user)
        cid = int(chat.rsplit("/", 1)[1])
        assert desk.get() == {"type": "request", "id": cid, "name": "Asha"}
        assert start(user) == chat  # a second click doesn't make a second request
        assert "Asha" in pro.get("/desk").text

    url = f"/ws/chat/{cid}"
    for who, origin in [(stranger, None), (user, "https://evil.example")]:
        with pytest.raises(WebSocketException), who.ws(url, origin) as ws:
            ws.get()

    with user.ws(url) as u, pro.ws(url) as p:
        assert u.get()["status"] == p.get()["status"] == "requested"
        u.send(type="message", content="Will I move this year?")
        assert u.get()["content"] == p.get()["content"] == "Will I move this year?"
        p.send(type="message", content="too early")  # must accept first
        assert p.get() == {"type": "status", "status": "requested"}
        assert user.post(f"/chat/{cid}/accept").status_code == 403
        assert stranger.post(f"/chat/{cid}/end").status_code == 404
        pro.post(f"/chat/{cid}/accept")
        assert u.get() == p.get() == {"type": "status", "status": "active"}
        assert p.get()["type"] == "changed"
        p.send(type="message", content="<b>Namaste</b>")
        got = u.get()
        assert got["sender"] == "astrologer" and got["content"] == "<b>Namaste</b>" and p.get() == got
        u.send(type="typing")
        assert p.get() == {"type": "typing", "sender": "user"}

        user.post(f"/chat/{cid}/end")
        assert u.get() == {"type": "status", "status": "ended"}
        u.send(type="message", content="one more")
        assert u.get() == {"type": "status", "status": "ended"}

    with SessionLocal() as db:
        assert db.query(Message).filter_by(conversation_id=cid).count() == 2
    page = pro.get(chat).text
    assert "Ascendant:" in page and "<b>Namaste" not in page
    # Reconnecting picks up only what was missed.
    with user.ws(f"{url}?after={got['id'] - 1}") as u:
        assert u.get()["id"] == got["id"]


def test_pausing_and_suspending_end_live_chats(server):
    pro, user, boss = (Person(server, n) for n in ("Pia", "Ravi", "Chief"))
    pro.post("/apply", **APPLICATION | {"name": "Pia Sen"})
    with SessionLocal() as db:
        db.query(User).filter_by(email=boss.email).one().is_admin = True
        db.commit()
        a_id, slug = db.query(Astrologer.id, Astrologer.slug).filter_by(name="Pia Sen").one()
        ravi = db.query(User.id).filter_by(email=user.email).scalar()
    assert boss.post("/admin/login", email=boss.email, password="correct horse").status_code == 303

    def open_chat():
        boss.post(f"/admin/astrologers/{a_id}/status", status="approved")
        pro.post("/desk/online", online="true")
        cid = user.post("/chat/start", slug=slug).headers["location"].rsplit("/", 1)[1]
        pro.post(f"/chat/{cid}/accept")
        return cid
    with user.ws(f"/ws/chat/{open_chat()}") as u:
        assert u.get()["status"] == "active"
        boss.post(f"/admin/astrologers/{a_id}/status", status="paused")
        assert u.get() == {"type": "status", "status": "ended"}
    assert user.get(f"/astrologers/{slug}").status_code == 404
    pro.post("/apply", **APPLICATION | {"name": "Pia Sen"})  # saving the profile doesn't lift the pause
    assert "Your profile is paused" in pro.get("/desk").text

    cid = open_chat()
    with user.ws(f"/ws/chat/{cid}") as u, pro.ws(f"/ws/chat/{cid}") as p:
        assert u.get()["status"] == p.get()["status"] == "active"
        assert boss.post(f"/admin/users/{ravi}/suspend").status_code == 303
        assert p.get() == {"type": "status", "status": "ended"} and u.get()["status"] == "ended"
        u.send(type="message", content="still here?")
        with pytest.raises(WebSocketException):
            u.get()
    assert user.get("/account").status_code == 303


def test_goes_offline_after_closing_every_page(server, monkeypatch):
    monkeypatch.setattr("celeste.routes.desk.OFFLINE_AFTER", 0.3)
    pro = Person(server, "Dev")
    pro.post("/apply", **APPLICATION | {"name": "Dev Shah"})
    with SessionLocal() as db:
        db.query(Astrologer).filter_by(name="Dev Shah").one().status = "approved"
        db.commit()
    pro.post("/desk/online", online="true")

    def online():
        with SessionLocal() as db:
            return db.query(Astrologer).filter_by(name="Dev Shah").one().is_online
    with pro.ws("/ws/desk"):
        time.sleep(0.6)
        assert online()
    with pro.ws("/ws/desk"):  # a page refresh: back within the grace period
        time.sleep(0.6)
        assert online()
    time.sleep(1)
    assert not online()
