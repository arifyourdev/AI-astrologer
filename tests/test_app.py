import itertools
import re

import pytest
from fastapi.testclient import TestClient

from celeste import ai, security
from celeste.main import app

_n = itertools.count()


@pytest.fixture(scope="module", autouse=True)
def running_app():
    with TestClient(app):
        yield


@pytest.fixture(autouse=True)
def fresh_limits():
    for limiter in (security.chat_limiter, security.login_limiter, security.tools_limiter):
        limiter.hits.clear()


@pytest.fixture(autouse=True)
def no_openai(monkeypatch):
    """Anything that isn't faked fails here instead of reaching the network."""
    def refuse():
        raise RuntimeError("tests must not call OpenAI")
    monkeypatch.setattr(ai, "_client", refuse)


@pytest.fixture
def fake_ai(monkeypatch):
    prompts = []

    def reply(messages):
        prompts.append(messages)
        yield from ["Hello ", "**stars**"]
    monkeypatch.setattr(ai, "stream_reply", reply)
    return prompts


def member(name="Asha") -> TestClient:
    c = TestClient(app, follow_redirects=False)
    c.email = f"user{next(_n)}@example.com"
    r = c.post("/register", data={"name": name, "email": c.email, "password": "correct horse"})
    assert r.status_code == 303
    return c


def admin_login(c: TestClient) -> TestClient:
    r = c.post("/admin/login", data={"email": c.email, "password": "correct horse"})
    assert r.status_code == 303 and r.headers["location"] == "/admin", r.text
    return c


def start(c, slug) -> int:
    r = c.post("/chat/start", data={"slug": slug})
    assert r.status_code == 303, r.text
    m = re.fullmatch(r"/chat/(\d+)", r.headers["location"])
    assert m, r.headers["location"]
    return int(m[1])


BIRTH = {"name": "Asha", "birth_date": "1990-08-15", "birth_time": "06:30", "birth_place": "Delhi, India", "preferred_style": "vedic"}


@pytest.mark.parametrize("path", ["/", "/astrologers", "/astrologers/celeste", "/kundli", "/birth-chart", "/horoscope", "/login", "/register", "/health"])
def test_public_pages(path):
    r = TestClient(app).get(path)
    assert r.status_code == 200
    if path != "/health":
        assert "Celeste" in r.text


@pytest.mark.parametrize("path", ["/account", "/apply", "/desk", "/chat/1", "/admin"])
def test_private_pages_ask_for_login(path):
    r = TestClient(app, follow_redirects=False).get(path)
    assert r.status_code == 303 and r.headers["location"] == f"{'/admin' if path == '/admin' else ''}/login?next={path}"


def test_filters():
    c = TestClient(app)
    tarot = c.get("/astrologers", params={"topic": "Tarot"}).text
    assert "/astrologers/luna" in tarot and "/astrologers/vedant" not in tarot
    assert "No human astrologers match yet" in c.get("/astrologers", params={"kind": "human"}).text


def test_chart_api():
    c = TestClient(app)
    r = c.post("/api/chart", json={"birth_date": "1990-08-15", "birth_time": "06:30", "place": "Delhi, India", "system": "vedic"})
    assert r.status_code == 200 and r.json()["ascendant"]["sign"] and r.json()["place"] == "Delhi, India"
    bad = {"birth_date": "1990-08-15", "place": "Zzzxqy", "system": "vedic"}
    assert c.post("/api/chart", json=bad).status_code == 422
    assert c.post("/api/chart", json=bad | {"place": "Delhi", "birth_time": "25:00"}).status_code == 422


def test_login_logout_and_duplicates():
    c = member()
    assert c.get("/account").status_code == 200
    old = c.cookies[security.COOKIE]
    c.post("/logout")
    assert c.get("/account", cookies={security.COOKIE: old}).status_code == 303  # really ended, not just forgotten
    c.cookies.clear()
    assert c.post("/login", data={"email": c.email, "password": "wrong"}).status_code == 401
    assert c.post("/login", data={"email": c.email, "password": "correct horse"}).status_code == 303
    dup = TestClient(app).post("/register", data={"name": "x", "email": c.email.upper(), "password": "12345678"})
    assert dup.status_code == 409


@pytest.mark.parametrize("target", ["https://evil.example", "//evil.example", "/\\evil.example", "/\t/evil.example"])
def test_login_never_redirects_to_other_sites(target):
    c = member()
    c.cookies.clear()
    r = c.post("/login", data={"email": c.email, "password": "correct horse", "next": target})
    assert r.headers["location"] == "/"


def test_login_is_rate_limited():
    c = TestClient(app)
    codes = [c.post("/login", data={"email": "a@b.co", "password": "x"}).status_code for _ in range(12)]
    assert codes[0] == 401 and codes[-1] == 429


def test_ai_chat_uses_chart_and_stops_at_free_limit(fake_ai):
    c = member()
    assert c.post("/account", data=BIRTH).status_code == 303
    cid = start(c, "vedant")
    r = c.post(f"/api/conversations/{cid}/messages", json={"content": "Career?"})
    assert r.text == "Hello **stars**"
    system = fake_ai[0][0]
    assert system["role"] == "system" and "Lagna:" in system["content"] and "dasha" in system["content"]
    assert fake_ai[0][-1] == {"role": "user", "content": "Career?"}
    assert "Hello **stars**" in c.get(f"/chat/{cid}").text  # saved
    for _ in range(2):
        assert c.post(f"/api/conversations/{cid}/messages", json={"content": "More"}).status_code == 200
    # Starting a new reading doesn't reset the limit.
    r = c.post("/chat/start", data={"slug": "luna", "new": "true"})
    other = r.headers["location"].rsplit("/", 1)[1]
    assert c.post(f"/api/conversations/{other}/messages", json={"content": "More"}).status_code == 429
    assert len(fake_ai) == 3


def test_ai_errors_stay_private(monkeypatch):
    def broken(_):
        raise RuntimeError("sk-secret-detail")
        yield
    monkeypatch.setattr(ai, "stream_reply", broken)
    c = member()
    r = c.post(f"/api/conversations/{start(c, 'celeste')}/messages", json={"content": "Hi"})
    assert "sk-secret" not in r.text and "ask again" in r.text


def test_chats_are_private(fake_ai):
    cid = start(member(), "celeste")
    stranger = member("Eve")
    assert stranger.get(f"/chat/{cid}").status_code == 404
    assert stranger.post(f"/api/conversations/{cid}/messages", json={"content": "hi"}).status_code == 404
    assert TestClient(app).post(f"/api/conversations/{cid}/messages", json={"content": "hi"}).status_code == 401


def test_typed_text_is_escaped():
    c = member("<script>alert(1)</script>")
    assert "<script>alert(1)" not in c.get("/account").text
    assert "<script>alert(1)" not in c.get("/apply").text


AREA = {"text": "Go gently.", "level": 3}
READING = {"overview": "A calm day.", "love": AREA, "work": AREA, "money": AREA, "wellbeing": AREA}


def test_horoscope_is_written_once_per_period(monkeypatch):
    calls = []
    monkeypatch.setattr(ai, "write_horoscope", lambda sign, label, start, end: calls.append((sign, (end - start).days)) or READING)
    c = TestClient(app)
    for _ in range(2):
        for period in ("today", "tomorrow", "week", "month"):
            assert "A calm day." in c.get(f"/horoscope/leo?period={period}").text
    assert [d for _, d in calls][:3] == [0, 0, 6] and calls[3][1] in (27, 28, 29, 30) and len(calls) == 4
    part = c.get("/horoscope/leo?period=week&part=true").text
    assert "A calm day." in part and "<html" not in part
    assert c.get("/horoscope/ophiuchus").status_code == c.get("/horoscope/leo?period=decade").status_code == 404


def test_home_never_waits_for_openai(monkeypatch):
    monkeypatch.setattr(ai, "write_horoscope", lambda *a: pytest.fail("home page must not generate"))
    r = TestClient(app).get("/")
    assert r.status_code == 200 and "data-load=" in r.text


@pytest.mark.parametrize("answer", ["not json", '{"overview": "x"}', '{"overview": "x", "love": {"text": "a", "level": 9}}'])
def test_bad_horoscope_answers_are_not_saved(monkeypatch, answer):
    from types import SimpleNamespace as N
    reply = N(choices=[N(message=N(content=answer))])
    monkeypatch.setattr(ai, "_client", lambda: N(chat=N(completions=N(create=lambda **k: reply))))
    r = TestClient(app).get("/horoscope/virgo")
    assert r.status_code == 200 and "ready yet" in r.text


def test_every_topic_card_leads_to_someone():
    from celeste.routes.pages import TOPIC_CARDS
    c = TestClient(app)
    for topic, _, _ in TOPIC_CARDS:
        assert "Nobody matches" not in c.get("/astrologers", params={"topic": topic}).text
