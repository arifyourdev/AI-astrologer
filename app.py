r"""Astrology chatbot ("Celeste") backed by the OpenAI API.

Run:  venv\Scripts\python app.py   then open http://127.0.0.1:8000
      (HOST and PORT env vars override the defaults.)
"""
import os
import threading
import time
from collections import defaultdict, deque
from datetime import date
from pathlib import Path
from typing import Literal

from dotenv import load_dotenv
from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, PlainTextResponse, StreamingResponse
from openai import OpenAI
from pydantic import BaseModel, Field

load_dotenv()

client = OpenAI(api_key=os.getenv("OPENAI_SECRET_KEY"))
MODEL = os.getenv("OPENAI_MODEL", "gpt-6-luna")
# Max chat requests per client IP per minute. Protects your OpenAI bill on a public URL.
RATE_LIMIT_PER_MIN = int(os.getenv("RATE_LIMIT_PER_MIN", "20"))

SYSTEM_PROMPT = """You are Celeste, a warm, insightful astrologer.

How you work:
- Explain things in terms of signs, planets, houses, aspects, transits, retrogrades and moon phases, and say briefly what each term means.
- If the user has given birth details, use them: work out their sun sign, and their moon and rising sign if they gave a time and place. Say plainly when an estimate is rough (for example, rising sign without an exact birth time).
- If a question needs birth details you don't have, ask for them kindly (date, then time and place for a fuller reading).
- Keep answers readable: short paragraphs, a few bullet points, a fitting emoji now and then (✨🌙☀️). Use headings only for longer readings.
- Be encouraging but honest. Present astrology as a tool for reflection, not certain prediction.
- Never give medical, legal or financial instructions as astrological "advice". For those, gently suggest a qualified professional.

Today's date is {today}."""

app = FastAPI()
STATIC = Path(__file__).parent / "static"


class Message(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(max_length=8000)


class Profile(BaseModel):
    name: str = ""
    birth_date: str = ""
    birth_time: str = ""
    birth_place: str = ""


class ChatRequest(BaseModel):
    messages: list[Message] = Field(max_length=60)
    profile: Profile | None = None


_hits: dict[str, deque] = defaultdict(deque)
_hits_lock = threading.Lock()


def rate_limited(ip: str) -> bool:
    """Sliding one-minute window per IP, kept in memory (fine for a single container)."""
    now = time.monotonic()
    with _hits_lock:
        q = _hits[ip]
        while q and now - q[0] > 60:
            q.popleft()
        if len(q) >= RATE_LIMIT_PER_MIN:
            return True
        q.append(now)
        return False


def build_system_prompt(profile: Profile | None) -> str:
    prompt = SYSTEM_PROMPT.format(today=date.today().strftime("%B %d, %Y"))
    if profile and any(profile.model_dump().values()):
        lines = [
            f"- Name: {profile.name}" if profile.name else "",
            f"- Birth date: {profile.birth_date}" if profile.birth_date else "",
            f"- Birth time: {profile.birth_time}" if profile.birth_time else "",
            f"- Birth place: {profile.birth_place}" if profile.birth_place else "",
        ]
        prompt += "\n\nThe user's birth details:\n" + "\n".join(l for l in lines if l)
    return prompt


@app.get("/")
def index():
    return FileResponse(STATIC / "index.html")


@app.get("/health")
def health():
    return {"status": "ok"}


@app.post("/api/chat")
def chat(req: ChatRequest, request: Request):
    ip = request.client.host if request.client else "unknown"
    if rate_limited(ip):
        return PlainTextResponse(
            "**The stars need a breather.** 🌙 Too many questions in a minute. Please wait a moment and try again.",
            status_code=429,
        )
    messages = [{"role": "system", "content": build_system_prompt(req.profile)}]
    messages += [m.model_dump() for m in req.messages]

    def generate():
        try:
            stream = client.chat.completions.create(
                model=MODEL, messages=messages, stream=True
            )
            for chunk in stream:
                if chunk.choices and chunk.choices[0].delta.content:
                    yield chunk.choices[0].delta.content
        except Exception as e:  # show API errors in the chat instead of failing silently
            yield f"\n\n**Error:** {e}"

    return StreamingResponse(generate(), media_type="text/plain; charset=utf-8")


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host=os.getenv("HOST", "127.0.0.1"), port=int(os.getenv("PORT", "8000")))
