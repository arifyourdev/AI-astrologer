"""Offline birth-place search over GeoNames cities (CC BY 4.0, geonames.org)."""
import unicodedata
from functools import lru_cache

from . import config


def _fold(s: str) -> str:
    s = unicodedata.normalize("NFKD", s)
    return "".join(c for c in s if not unicodedata.combining(c)).lower().strip()


@lru_cache(maxsize=1)
def _places() -> list[tuple]:
    """(search names, label, lat, lon, tz), biggest cities first."""
    d = config.GEODATA_DIR
    countries, states = {}, {}
    for line in (d / "countryInfo.txt").read_text(encoding="utf-8").splitlines():
        if line and not line.startswith("#"):
            c = line.split("\t")
            countries[c[0]] = c[4]
    for line in (d / "admin1CodesASCII.txt").read_text(encoding="utf-8").splitlines():
        c = line.split("\t")
        states[c[0]] = c[1]
    rows = []
    with open(d / "cities5000.txt", encoding="utf-8") as f:
        for line in f:
            c = line.rstrip("\n").split("\t")
            country = countries.get(c[8], c[8])
            state = states.get(f"{c[8]}.{c[10]}", "")
            label = ", ".join(x for x in (c[1], state if state != c[1] else "", country) if x)
            # Alternate Latin spellings let old names work (Bombay, Calcutta).
            names = {_fold(c[1]), _fold(c[2])} | {_fold(a) for a in c[3].split(",") if a.isascii() and len(a) > 3}
            rows.append((int(c[14] or 0), tuple(names), label, _fold(label), float(c[4]), float(c[5]), c[17]))
    rows.sort(key=lambda r: -r[0])
    return [r[1:] for r in rows]


@lru_cache(maxsize=2048)
def search(query: str, limit: int = 7) -> list[dict]:
    parts = [_fold(p) for p in query.split(",") if p.strip()]
    if not parts or len(parts[0]) < 2:
        return []
    out = []
    for names, label, folded, lat, lon, tz in _places():
        if any(n.startswith(parts[0]) for n in names) and all(p in folded for p in parts[1:]):
            out.append({"label": label, "lat": lat, "lon": lon, "tz": tz})
            if len(out) >= limit:
                break
    return out
