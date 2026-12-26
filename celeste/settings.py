"""Settings an admin can change while the site is running. Kept in memory; there is a single server process."""
from . import config

DEFAULTS = {
    "free_ai_messages": config.FREE_AI_MESSAGES_PER_DAY,  # per account in 24 hours
    "ai_enabled": True,
    "signups_open": True,
    "site_notice": "",
    "desk_notice": "",
}
_current = dict(DEFAULTS)


def get(key: str):
    return _current[key]


def load(db) -> None:
    from .models import Setting
    _current.clear()
    _current.update(DEFAULTS)
    _current.update({row.key: row.value for row in db.query(Setting) if row.key in DEFAULTS})


def save(db, values: dict) -> list[str]:
    """Stores changed values and returns their names."""
    from .models import Setting
    changed = [k for k, v in values.items() if _current[k] != v]
    for key in changed:
        db.merge(Setting(key=key, value=values[key]))
    db.commit()
    load(db)
    return changed
