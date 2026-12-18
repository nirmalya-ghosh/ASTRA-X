from datetime import datetime, timezone

import numpy as np
from astropy.coordinates import get_body_barycentric_posvel
from astropy.time import Time

from astrax_engine.analysis.orbit import (
    _ecl_to_eq,
    _eq_to_ecl,
    _vec_to_radec,
    estimate_orbit,
    propagate_kepler,
)


def test_estimate_orbit_requires_three_observations():
    assert estimate_orbit([
        {"ra": 10.0, "dec": 20.0, "time": "2026-01-01T00:00:00"},
        {"ra": 10.1, "dec": 20.1, "time": "2026-01-01T00:10:00"},
    ]) is None


def test_estimate_orbit_marks_short_arc_as_insufficient():
    result = estimate_orbit([
        {"ra": 10.0, "dec": 20.0, "time": "2026-01-01T00:00:00"},
        {"ra": 10.1, "dec": 20.1, "time": "2026-01-01T00:30:00"},
        {"ra": 10.2, "dec": 20.2, "time": "2026-01-01T01:00:00"},
    ])

    assert result is not None
    assert result["status"] == "insufficient_arc"
    assert result["observations_count"] == 3
    assert result["estimated_elements"] == {"a": None, "e": None, "i": None}


def test_estimate_orbit_marks_multi_night_collinear_arc_as_unavailable_status():
    result = estimate_orbit([
        {"ra": 10.0, "dec": 20.0, "time": "2026-01-01T00:00:00"},
        {"ra": 10.1, "dec": 20.1, "time": "2026-01-02T00:30:00"},
        {"ra": 10.2, "dec": 20.2, "time": "2026-01-03T01:00:00"},
    ])

    assert result is not None
    assert result["status"] == "unavailable"
    assert result["time_span_hours"] > 24


def test_estimate_orbit_recovers_main_belt_keplerian_elements():
    # Generate synthetic sky positions for a main-belt asteroid over 20 days
    t0 = Time("2026-03-01T00:00:00", scale="utc")
    # Circular-ish inclined main-belt state at 2.6 AU
    r0 = np.array([2.2, 1.3, 0.35], dtype=float)
    v_circ = np.sqrt((0.01720209895 ** 2) / np.linalg.norm(r0))
    v0 = np.array([-0.52 * v_circ, 0.82 * v_circ, 0.18 * v_circ], dtype=float)

    obs = []
    for day in [0.0, 5.0, 10.0, 15.0, 20.0]:
        t = t0 + day
        pos_e, _ = get_body_barycentric_posvel("earth", t)
        pos_s, _ = get_body_barycentric_posvel("sun", t)
        earth_ecl = _eq_to_ecl((pos_e.xyz - pos_s.xyz).to_value("AU"))
        r_obj, _ = propagate_kepler(r0, v0, day)
        ra, dec = _vec_to_radec(r_obj - earth_ecl)
        obs.append({"ra": ra, "dec": dec, "time": t.isot})

    result = estimate_orbit(obs)
    assert result is not None
    assert result["status"] == "preliminary_orbit"
    assert result["rms_arcsec"] < 0.1
    elems = result["estimated_elements"]
    assert 2.0 < elems["a"] < 3.5
    assert 0.0 <= elems["e"] < 0.4
    assert 5.0 < elems["i"] < 25.0
    assert result["uncertainties"]["sigma_a"] is not None
    assert len(result["residuals"]) == 5
    assert result["prediction_24h"]["ra_deg"] >= 0.0
    assert len(result["trajectory_au"]) == 64
