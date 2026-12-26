r"""Run locally:  venv\Scripts\python app.py   then open http://127.0.0.1:8000
(HOST and PORT env vars override the defaults.) The application itself is in celeste/.
"""
import os

from celeste.main import app  # noqa: F401  (the container runs "uvicorn app:app")

if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host=os.getenv("HOST", "127.0.0.1"), port=int(os.getenv("PORT", "8000")))
