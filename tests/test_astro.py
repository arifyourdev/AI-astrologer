"""Chart maths checked against independent astronomy, not against our own output."""
from datetime import datetime, timedelta, timezone

import pytest
from skyfield import almanac
from skyfield.api import wgs84

from celeste import astro


def angle_diff(a, b):
    return abs((a - b + 180) % 360 - 180)


@pytest.mark.parametrize("lat,lon,day", [
    (28.6139, 77.2090, "1990-08-15"), (51.5074, -0.1278, "2000-12-21"), (-33.8688, 151.2093, "1975-03-10"),
    (40.7128, -74.0060, "2024-06-20"),
])
def test_ascendant_matches_sun_at_sunrise(lat, lon, day):
    """At sunrise the Sun sits on the eastern horizon, so ascendant ≈ Sun longitude."""
    ts, eph = astro._ts(), astro._eph()
    d = datetime.fromisoformat(day).replace(tzinfo=timezone.utc)
    t0, t1 = ts.from_datetime(d), ts.from_datetime(d + timedelta(days=1))
    # Geometric sunrise (altitude 0, no refraction) keeps the comparison clean.
    observer = eph["earth"] + wgs84.latlon(lat, lon)
    times, _ = almanac.find_risings(observer, eph["sun"], t0, t1, horizon_degrees=0.0)
    t = times[0]
    asc = astro.ascendant(t, lat, lon)
    sun = astro._longitudes(t.utc_datetime(), astro.CLASSICAL)["Sun"][0]
    assert angle_diff(asc, sun) < 0.2


def test_sun_at_march_equinox_is_zero_aries():
    sun = astro._longitudes(datetime(2024, 3, 20, 3, 6, tzinfo=timezone.utc), astro.CLASSICAL)["Sun"][0]
    assert angle_diff(sun, 0) < 0.01  # 2024 equinox was 03:06 UTC


def test_known_retrograde():
    # Mercury was retrograde 1-25 April 2024, direct in mid-May.
    pos = lambda m, d: astro._longitudes(datetime(2024, m, d, tzinfo=timezone.utc), astro.CLASSICAL)
    assert pos(4, 12)["Mercury"][1] is True
    assert pos(5, 15)["Mercury"][1] is False
    assert pos(4, 12)["Sun"][1] is False


def test_lahiri_ayanamsa_2000():
    t = astro._ts().utc(2000, 1, 1)
    assert astro.lahiri_ayanamsa(t) == pytest.approx(23.853, abs=0.01)  # 23°51'


def test_mean_node_reference_value():
    # Meeus example 22.a / 47: 1987 April 10, mean node 11.2531 degrees.
    t = astro._ts().tt_jd(2446895.5)
    assert astro.mean_node(t) == pytest.approx(11.2531, abs=0.001)


def test_dasha_covers_120_years_and_has_current():
    c = astro.compute_chart("1990-08-15", "06:30", 28.6139, 77.2090, "Asia/Kolkata", "vedic")
    d = c["dasha"]
    assert len(d["maha"]) == 9 and d["current"] and d["current_antar"]
    span = (datetime.fromisoformat(d["maha"][-1]["end"]) - datetime.fromisoformat(d["maha"][0]["start"])).days
    assert abs(span - 120 * 365.25) <= 2
    assert d["maha"][0]["lord"] == c["planets"][1]["nakshatra_lord"]
    assert all(1 <= p["house"] <= 12 for p in c["planets"])


def test_unknown_time_has_no_houses():
    c = astro.compute_chart("1990-08-15", "", 28.6, 77.2, "Asia/Kolkata", "western")
    assert c["ascendant"] is None and "house" not in c["planets"][0]
    assert c["sun_sign"] == "Leo"


def test_rejects_out_of_range():
    with pytest.raises(ValueError):
        astro.compute_chart("1850-01-01", "10:00", 0, 0, "UTC")
