"""Birth charts from real planetary positions (NASA JPL ephemeris via Skyfield).

Vedic charts are sidereal (Lahiri ayanamsa, mean lunar nodes); Western charts are tropical.
Both use whole-sign houses. Birth years 1900-2050.
"""
import math
from datetime import date, datetime, timedelta, timezone
from functools import lru_cache
from zoneinfo import ZoneInfo

from skyfield.api import load, load_file
from skyfield.framelib import ecliptic_frame

from . import config

# (Western name, Vedic name, symbol)
SIGNS = [
    ("Aries", "Mesha", "♈"), ("Taurus", "Vrishabha", "♉"), ("Gemini", "Mithuna", "♊"),
    ("Cancer", "Karka", "♋"), ("Leo", "Simha", "♌"), ("Virgo", "Kanya", "♍"),
    ("Libra", "Tula", "♎"), ("Scorpio", "Vrishchika", "♏"), ("Sagittarius", "Dhanu", "♐"),
    ("Capricorn", "Makara", "♑"), ("Aquarius", "Kumbha", "♒"), ("Pisces", "Meena", "♓"),
]
NAKSHATRAS = [
    "Ashwini", "Bharani", "Krittika", "Rohini", "Mrigashira", "Ardra", "Punarvasu", "Pushya", "Ashlesha",
    "Magha", "Purva Phalguni", "Uttara Phalguni", "Hasta", "Chitra", "Swati", "Vishakha", "Anuradha", "Jyeshtha",
    "Mula", "Purva Ashadha", "Uttara Ashadha", "Shravana", "Dhanishta", "Shatabhisha",
    "Purva Bhadrapada", "Uttara Bhadrapada", "Revati",
]
NAKSHATRA_SPAN = 360 / 27
DASHA_ORDER = ["Ketu", "Venus", "Sun", "Moon", "Mars", "Rahu", "Jupiter", "Saturn", "Mercury"]
DASHA_YEARS = {"Ketu": 7, "Venus": 20, "Sun": 6, "Moon": 10, "Mars": 7, "Rahu": 18, "Jupiter": 16, "Saturn": 19, "Mercury": 17}
YEAR = 365.25

CLASSICAL = [
    ("Sun", "sun"), ("Moon", "moon"), ("Mars", "mars barycenter"), ("Mercury", "mercury"),
    ("Jupiter", "jupiter barycenter"), ("Venus", "venus"), ("Saturn", "saturn barycenter"),
]
OUTER = [("Uranus", "uranus barycenter"), ("Neptune", "neptune barycenter"), ("Pluto", "pluto barycenter")]

MIN_YEAR, MAX_YEAR = 1900, 2050


@lru_cache(maxsize=1)
def _eph():
    return load_file(str(config.EPHEMERIS_PATH))


@lru_cache(maxsize=1)
def _ts():
    return load.timescale(builtin=True)


def _centuries(t) -> float:
    return (t.tt - 2451545.0) / 36525


def lahiri_ayanamsa(t) -> float:
    c = _centuries(t)
    return 23.85306 + 1.396971 * c + 0.000308 * c * c


def mean_node(t) -> float:
    """Mean ascending lunar node (Rahu / North Node), tropical (Meeus ch. 47)."""
    c = _centuries(t)
    return (125.04452 - 1934.136261 * c + 0.0020708 * c * c + c ** 3 / 450000) % 360


def ascendant(t, lat: float, lon: float) -> float:
    """Tropical longitude rising on the eastern horizon."""
    eps = math.radians(23.439291 - 0.0130042 * _centuries(t))
    ramc = math.radians((t.gast * 15 + lon) % 360)
    phi = math.radians(lat)
    return math.degrees(math.atan2(
        math.cos(ramc), -(math.sin(ramc) * math.cos(eps) + math.tan(phi) * math.sin(eps)))) % 360


def _longitudes(utc: datetime, bodies) -> dict[str, tuple[float, bool]]:
    """Apparent tropical longitude and retrograde flag for each body."""
    ts, eph = _ts(), _eph()
    t = ts.from_datetime(utc)
    pair = ts.tt_jd([t.tt, t.tt + 0.5])
    earth = eph["earth"].at(pair)
    out = {}
    for name, key in bodies:
        _, lon, _ = earth.observe(eph[key]).apparent().frame_latlon(ecliptic_frame)
        a, b = lon.degrees
        out[name] = (float(a) % 360, bool((b - a + 540) % 360 - 180 < 0))
    return out


def _sign_info(lon: float) -> dict:
    i = int(lon // 30) % 12
    deg = lon % 30
    d = int(deg)
    return {
        "lon": round(lon, 4), "sign_index": i, "sign": SIGNS[i][0], "rashi": SIGNS[i][1], "symbol": SIGNS[i][2],
        "degree": f"{d}°{int((deg - d) * 60):02d}′",
    }


def _nakshatra(lon: float) -> dict:
    i = int(lon // NAKSHATRA_SPAN) % 27
    pada = int((lon % NAKSHATRA_SPAN) // (NAKSHATRA_SPAN / 4)) + 1
    return {"nakshatra": NAKSHATRAS[i], "pada": pada, "nakshatra_lord": DASHA_ORDER[i % 9]}


def vimshottari(moon_lon: float, birth: datetime, now: datetime) -> dict:
    """Maha dasha timeline from the Moon's nakshatra, with antardashas for the current period."""
    first = int(moon_lon // NAKSHATRA_SPAN) % 9
    elapsed = (moon_lon % NAKSHATRA_SPAN) / NAKSHATRA_SPAN
    start = birth - timedelta(days=elapsed * DASHA_YEARS[DASHA_ORDER[first]] * YEAR)
    maha, current, antar, cur_antar = [], None, [], None
    for k in range(9):
        lord = DASHA_ORDER[(first + k) % 9]
        end = start + timedelta(days=DASHA_YEARS[lord] * YEAR)
        period = {"lord": lord, "start": start.date().isoformat(), "end": end.date().isoformat()}
        maha.append(period)
        if start <= now < end:
            current = period
            s = start
            for j in range(9):
                sub = DASHA_ORDER[(DASHA_ORDER.index(lord) + j) % 9]
                e = s + timedelta(days=DASHA_YEARS[lord] * DASHA_YEARS[sub] / 120 * YEAR)
                p = {"lord": sub, "start": s.date().isoformat(), "end": e.date().isoformat()}
                antar.append(p)
                if s <= now < e:
                    cur_antar = p
                s = e
        start = end
    return {"maha": maha, "current": current, "antar": antar, "current_antar": cur_antar}


def compute_chart(birth_date: str, birth_time: str | None, lat: float, lon: float, tz: str, system: str = "vedic") -> dict:
    """Full chart. Without a birth time: noon is used and ascendant/houses are left out."""
    d = date.fromisoformat(birth_date)
    if not MIN_YEAR <= d.year <= MAX_YEAR:
        raise ValueError(f"Birth year must be between {MIN_YEAR} and {MAX_YEAR}.")
    if not (-66 <= lat <= 66):
        raise ValueError("Charts for places inside the polar circles aren't supported.")
    time_known = bool(birth_time)
    local = datetime.fromisoformat(f"{birth_date}T{birth_time or '12:00'}").replace(tzinfo=ZoneInfo(tz))
    utc = local.astimezone(timezone.utc)
    t = _ts().from_datetime(utc)
    vedic = system == "vedic"
    offset = lahiri_ayanamsa(t) if vedic else 0.0

    positions = _longitudes(utc, CLASSICAL if vedic else CLASSICAL + OUTER)
    node = mean_node(t)
    positions["Rahu" if vedic else "North Node"] = (node, True)
    if vedic:
        positions["Ketu"] = ((node + 180) % 360, True)

    asc = None
    if time_known:
        asc_lon = (ascendant(t, lat, lon) - offset) % 360
        asc = _sign_info(asc_lon)
        if vedic:
            asc |= _nakshatra(asc_lon)

    planets = []
    for name, (trop, retro) in positions.items():
        p_lon = (trop - offset) % 360
        p = {"name": name, **_sign_info(p_lon), "retrograde": bool(retro) and name not in ("Rahu", "Ketu", "North Node")}
        if vedic:
            p |= _nakshatra(p_lon)
        if asc:
            p["house"] = (p["sign_index"] - asc["sign_index"]) % 12 + 1
        planets.append(p)

    by_name = {p["name"]: p for p in planets}
    moon = by_name["Moon"]
    chart = {
        "system": system, "time_known": time_known, "birth_date": birth_date, "birth_time": birth_time or "",
        "utc": utc.strftime("%Y-%m-%d %H:%M UTC"), "timezone": tz, "ascendant": asc, "planets": planets,
        "sun_sign": by_name["Sun"]["sign"], "moon_sign": moon["sign"],
    }
    if vedic:
        chart["ayanamsa"] = round(offset, 4)
        chart["moon_nakshatra"] = f"{moon['nakshatra']} (pada {moon['pada']})"
        chart["dasha"] = vimshottari(moon["lon"], utc, datetime.now(timezone.utc))
    return chart


def chart_facts(chart: dict) -> str:
    """Compact text version of a chart, given to the AI astrologers."""
    vedic = chart["system"] == "vedic"
    label = "Vedic (sidereal, Lahiri)" if vedic else "Western (tropical)"
    lines = [f"{label} chart, whole-sign houses:"]
    if chart["ascendant"]:
        a = chart["ascendant"]
        lines.append(f"- {'Lagna' if vedic else 'Rising sign'}: {a['sign']}{' (' + a['rashi'] + ')' if vedic else ''} {a['degree']}")
    else:
        lines.append("- Birth time unknown: no ascendant or houses; Moon position is approximate.")
    for p in chart["planets"]:
        s = f"- {p['name']}: {p['sign']} {p['degree']}"
        if "house" in p:
            s += f", house {p['house']}"
        if vedic:
            s += f", {p['nakshatra']} pada {p['pada']}"
        if p["retrograde"]:
            s += ", retrograde"
        lines.append(s)
    d = chart.get("dasha")
    if d and d["current"]:
        s = f"- Current Vimshottari dasha: {d['current']['lord']} (until {d['current']['end']})"
        if d["current_antar"]:
            s += f", antardasha {d['current_antar']['lord']} (until {d['current_antar']['end']})"
        lines.append(s)
    return "\n".join(lines)
