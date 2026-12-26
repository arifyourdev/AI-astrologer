"""Settings, all read from environment variables (or .env locally)."""
import os
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

BASE_DIR = Path(__file__).resolve().parent.parent
PKG_DIR = Path(__file__).resolve().parent

# SQLite database lives here. In Docker this is a volume so data survives deploys.
DATA_DIR = Path(os.getenv("DATA_DIR") or BASE_DIR / "data")
DATA_DIR.mkdir(parents=True, exist_ok=True)
DATABASE_URL = os.getenv("DATABASE_URL") or f"sqlite:///{(DATA_DIR / 'celeste.db').as_posix()}"


def _first_existing(*paths: Path) -> Path:
    return next((p for p in paths if p.exists()), paths[0])


# Read-only reference data: baked into the Docker image, or downloaded into data/ locally.
EPHEMERIS_PATH = _first_existing(BASE_DIR / "reference" / "de421.bsp", BASE_DIR / "data" / "de421.bsp")
GEODATA_DIR = _first_existing(BASE_DIR / "reference" / "geodata", BASE_DIR / "data" / "geodata")

OPENAI_API_KEY = os.getenv("OPENAI_SECRET_KEY", "")
OPENAI_MODEL = os.getenv("OPENAI_MODEL", "gpt-6-luna")

# Chat requests per client IP per minute. Protects the OpenAI bill on a public URL.
RATE_LIMIT_PER_MIN = int(os.getenv("RATE_LIMIT_PER_MIN", "20"))
# Free messages to AI astrologers per user per day (UTC).
FREE_AI_MESSAGES_PER_DAY = int(os.getenv("FREE_AI_MESSAGES_PER_DAY", "30"))
SESSION_DAYS = 30
# "Today" for horoscopes and readings.
SITE_TZ = os.getenv("SITE_TZ", "Asia/Kolkata")
