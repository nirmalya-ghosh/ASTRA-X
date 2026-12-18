from types import SimpleNamespace
import numpy as np
from astropy.io import fits
from astropy.wcs import WCS
from astrax_engine.analysis.evidence import measure
from astrax_engine.analysis import verification
from astrax_engine.detection.evaluation import evaluate_detections


def test_measured_sky_position(tmp_path):
    w = WCS(naxis=2)
    w.wcs.crpix = [33, 33]
    w.wcs.crval = [210, 15]
    w.wcs.cdelt = [-0.001, 0.001]
    w.wcs.ctype = ["RA---TAN", "DEC--TAN"]
    y, x = np.indices((64, 64))
    data = np.random.default_rng(4).normal(size=x.shape) + 100 * np.exp(
        -((x - 32) ** 2 + (y - 32) ** 2) / 3
    )
    path = tmp_path / "image.fits"
    hdr = w.to_header()
    fits.writeto(path, data, hdr)
    _, rows = measure(SimpleNamespace(file_path=path, header_json=dict(hdr)), 3, 5)
    assert abs(rows[0]["ra"] - 210) < 0.0001
    assert abs(rows[0]["dec"] - 15) < 0.0001


def test_unavailable_is_not_no_match(monkeypatch):
    def broken(*args):
        raise RuntimeError("outage")

    monkeypatch.setattr(verification, "query_mpc", broken)
    assert verification.verify_candidate(2, 1, "2026-01-01")["status"] == "unavailable"
    monkeypatch.setattr(verification, "query_mpc", lambda *args: [])
    assert verification.verify_candidate(2, 1, "2026-01-01")["status"] == "unknown"


def test_radius_before_assignment():
    score = evaluate_detections(
        [dict(x=0, y=0), dict(x=3, y=0)],
        [dict(x=0, y=0), dict(x=0, y=3)],
        match_radius_px=3,
    )
    assert score.true_positives == 2 and score.jaccard == 1
