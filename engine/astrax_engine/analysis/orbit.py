"""Assess observation span. No orbital solution is inferred."""

from astropy.time import Time


def estimate_orbit(tracklet):
    try:
        times = sorted(
            {float(Time(obs["time"]).jd) for obs in tracklet if obs.get("time")}
        )
    except (TypeError, ValueError):
        return None
    if len(times) < 3:
        return None
    hours = (times[-1] - times[0]) * 24
    return dict(
        status="insufficient_arc" if hours < 24 else "unavailable",
        time_span_hours=hours,
        observations_count=len(times),
        note="No orbit solver configured.",
        estimated_elements=dict(a=None, e=None, i=None),
    )
