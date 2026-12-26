import os
import tempfile

# Must be set before celeste is imported: tests never touch the real database or OpenAI.
os.environ["DATA_DIR"] = tempfile.mkdtemp(prefix="celeste-test-")
os.environ["DATABASE_URL"] = ""
os.environ["OPENAI_SECRET_KEY"] = "test"
os.environ["FREE_AI_MESSAGES_PER_DAY"] = "3"

import pytest  # noqa: E402

from celeste.db import Base, engine  # noqa: E402


@pytest.fixture(scope="module", autouse=True)
def clean_database():
    """Each test file starts with an empty database; starting the app fills it again."""
    from celeste import models  # noqa: F401  (registers the tables)
    Base.metadata.drop_all(engine)
