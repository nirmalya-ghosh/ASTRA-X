"""Link registered FITS detections in frame order. Speeds use pixels per frame."""

import math
from collections import defaultdict

from .orbit import estimate_orbit
from .tracking import ObjectTracker


def select_tracks(frames, candidates, persistence, min_speed, gate=15):
    by_frame = defaultdict(list)
    for c in candidates:
        by_frame[c.frame_id].append(c)
    tracker = ObjectTracker(distance_threshold=gate)
    histories = {}
    for i, f in enumerate(frames):
        detections = [
            dict(x=c.x_centroid, y=c.y_centroid, candidate=c, index=i, time=f.date_obs)
            for c in by_frame.pop(f.id, [])
        ]
        for track in tracker.update(detections):
            histories[track["id"]] = track["history"]
    # Keep non-FITS results from mixed datasets.
    selected = [c for group in by_frame.values() for c in group]
    for tid, h in histories.items():
        if len(h) < max(2, persistence):
            continue
        span = h[-1]["index"] - h[0]["index"]
        dx, dy = ((h[-1][axis] - h[0][axis]) / span for axis in ("x", "y"))
        speed = math.hypot(dx, dy)
        if speed < min_speed:
            continue
        obs = [
            dict(ra=p["candidate"].ra, dec=p["candidate"].dec, time=p["time"])
            for p in h
            if p["time"]
            and p["candidate"].ra is not None
            and p["candidate"].dec is not None
        ]
        arc = estimate_orbit(obs)
        residuals = [
            math.hypot(
                p["x"] - h[0]["x"] - dx * (p["index"] - h[0]["index"]),
                p["y"] - h[0]["y"] - dy * (p["index"] - h[0]["index"]),
            )
            for p in h
        ]
        rms = math.sqrt(sum(r * r for r in residuals) / len(h))
        angular_speed = None
        if len(obs) >= 2:
            from astropy.coordinates import SkyCoord
            from astropy.time import Time

            try:
                start, end = obs[0], obs[-1]
                hours = (Time(end["time"]) - Time(start["time"])).to_value("hour")
                if hours > 0:
                    a, b = [
                        SkyCoord(q["ra"], q["dec"], unit="deg") for q in (start, end)
                    ]
                    angular_speed = float(a.separation(b).arcsec / hours)
            except ValueError:
                pass
        for p in h:
            c = p["candidate"]
            c.motion_dx, c.motion_dy, c.motion_speed = dx, dy, speed
            c.motion_angle = math.degrees(math.atan2(dy, dx))
            c.detection_count = len(h)
            c.persistence_score = len(h) / len(frames)
            c.metadata_json = {
                **(c.metadata_json or {}),
                "track_id": tid,
                "linear_rms_px": rms,
                "motion_arcsec_hour": angular_speed,
                "arc": arc,
                "speed_unit": "px/frame",
            }
            selected.append(c)
    return selected
