"""Refresh the static JPL Horizons vector snapshot with a sequential query per object."""

import json
import time
from pathlib import Path

import numpy as np
from astroquery.jplhorizons import Horizons


def snapshot():
    data = {}
    for name, code in [
        ("Earth", "399"),
        ("Mercury", "199"),
        ("Venus", "299"),
        ("Mars", "499"),
        ("Jupiter", "599"),
        ("Saturn", "699"),
        ("Uranus", "799"),
        ("Neptune", "899"),
        ("Ceres", "1"),
        ("Vesta", "4"),
        ("Eros", "433"),
    ]:
        obj = Horizons(
            id=code,
            location="500@10",
            id_type="smallbody" if name in ("Ceres", "Vesta", "Eros") else None,
            epochs=dict(start="2026-01-01", stop="2027-01-01", step="5d"),
        )
        rows = obj.vectors()
        assert name.lower() in str(rows["targetname"][0]).lower() and len(rows) == 74
        xyz = np.stack([np.asarray(rows[k]) for k in ("x", "y", "z")], axis=1)
        normal = np.cross(xyz[0], [rows[k][0] for k in ("vx", "vy", "vz")])
        data[name] = dict(
            id=code,
            positions=xyz.tolist(),
            inclination=float(
                np.degrees(np.arccos(normal[2] / np.linalg.norm(normal)))
            ),
        )
        time.sleep(1)
    path = Path("frontend/src/app/solar/vectors.json")
    path.parent.mkdir(exist_ok=True)
    path.write_text(json.dumps(data, allow_nan=False))


if __name__ == "__main__":
    snapshot()
