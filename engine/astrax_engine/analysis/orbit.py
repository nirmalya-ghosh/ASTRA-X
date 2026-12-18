"""Preliminary Orbit Determination (Gauss + Keplerian nonlinear least squares) and uncertainty propagation."""

from __future__ import annotations

import math
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
from astropy.coordinates import SkyCoord, get_body_barycentric_posvel
from astropy.time import Time
from scipy.optimize import least_squares

# Gaussian gravitational constant (rad / day) and solar GM in AU^3 / day^2
GAUSS_K = 0.01720209895
MU_SUN = GAUSS_K ** 2
C_AU_PER_DAY = 173.144632674
OBLIQUITY_RAD = math.radians(23.43929111)
ARCSEC_PER_RAD = 206264.806247


def _eq_to_ecl(vec: np.ndarray) -> np.ndarray:
    """Rotate 3-vector(s) from ICRS equatorial to J2000 Mean Ecliptic."""
    c, s = math.cos(OBLIQUITY_RAD), math.sin(OBLIQUITY_RAD)
    rot = np.array([[1.0, 0.0, 0.0], [0.0, c, s], [0.0, -s, c]], dtype=float)
    return rot @ vec


def _ecl_to_eq(vec: np.ndarray) -> np.ndarray:
    """Rotate 3-vector(s) from J2000 Mean Ecliptic back to ICRS equatorial."""
    c, s = math.cos(OBLIQUITY_RAD), math.sin(OBLIQUITY_RAD)
    rot = np.array([[1.0, 0.0, 0.0], [0.0, c, -s], [0.0, s, c]], dtype=float)
    return rot @ vec


def _los_vector_ecl(ra_deg: float, dec_deg: float) -> np.ndarray:
    ra = math.radians(ra_deg)
    dec = math.radians(dec_deg)
    eq = np.array(
        [math.cos(dec) * math.cos(ra), math.cos(dec) * math.sin(ra), math.sin(dec)],
        dtype=float,
    )
    return _eq_to_ecl(eq)


def _vec_to_radec(vec_ecl: np.ndarray) -> Tuple[float, float]:
    eq = _ecl_to_eq(vec_ecl)
    norm = float(np.linalg.norm(eq))
    if norm == 0:
        return 0.0, 0.0
    eq = eq / norm
    dec = math.asin(max(-1.0, min(1.0, float(eq[2]))))
    ra = math.atan2(float(eq[1]), float(eq[0])) % (2.0 * math.pi)
    return math.degrees(ra), math.degrees(dec)


def _stumpff(z: float) -> Tuple[float, float]:
    if z > 1e-6:
        sz = math.sqrt(z)
        return (1.0 - math.cos(sz)) / z, (sz - math.sin(sz)) / (sz * z)
    if z < -1e-6:
        sz = math.sqrt(-z)
        return (math.cosh(sz) - 1.0) / (-z), (math.sinh(sz) - sz) / ((-z) * sz)
    return (
        0.5 - z / 24.0 + z * z / 720.0,
        1.0 / 6.0 - z / 120.0 + z * z / 5040.0,
    )


def propagate_kepler(r0: np.ndarray, v0: np.ndarray, dt_days: float) -> Tuple[np.ndarray, np.ndarray]:
    """Propagate heliocentric state (r0, v0) in AU and AU/day by dt_days."""
    if abs(dt_days) < 1e-12:
        return r0.copy(), v0.copy()

    r0_norm = float(np.linalg.norm(r0))
    v0_sq = float(np.dot(v0, v0))
    vr0 = float(np.dot(r0, v0)) / max(r0_norm, 1e-12)
    alpha = 2.0 / r0_norm - v0_sq / MU_SUN
    sqrt_mu = math.sqrt(MU_SUN)

    if abs(alpha) > 1e-8:
        chi = sqrt_mu * abs(alpha) * dt_days
    else:
        chi = sqrt_mu * dt_days / max(r0_norm, 0.1)

    for _ in range(40):
        z = alpha * chi * chi
        c_z, s_z = _stumpff(z)
        chi2 = chi * chi
        chi3 = chi2 * chi
        f_val = (
            r0_norm * vr0 / sqrt_mu * chi2 * c_z
            + (1.0 - alpha * r0_norm) * chi3 * s_z
            + r0_norm * chi
            - sqrt_mu * dt_days
        )
        fp_val = (
            r0_norm * vr0 / sqrt_mu * chi * (1.0 - alpha * chi2 * s_z)
            + (1.0 - alpha * r0_norm) * chi2 * c_z
            + r0_norm
        )
        if abs(fp_val) < 1e-14:
            break
        step = f_val / fp_val
        chi -= step
        if abs(step) < 1e-11:
            break

    z = alpha * chi * chi
    c_z, s_z = _stumpff(z)
    f = 1.0 - (chi * chi / r0_norm) * c_z
    g = dt_days - (chi ** 3 / sqrt_mu) * s_z
    r = f * r0 + g * v0
    r_norm = float(np.linalg.norm(r))
    if r_norm < 1e-9:
        return r0.copy(), v0.copy()
    f_dot = (sqrt_mu / (r_norm * r0_norm)) * (alpha * (chi ** 3) * s_z - chi)
    g_dot = 1.0 - (chi * chi / r_norm) * c_z
    v = f_dot * r0 + g_dot * v0
    return r, v


def state_to_elements(r: np.ndarray, v: np.ndarray, epoch_jd: float) -> Dict[str, Any]:
    """Convert heliocentric ecliptic (r, v) in AU, AU/day to Keplerian elements."""
    r_norm = float(np.linalg.norm(r))
    v_sq = float(np.dot(v, v))
    h = np.cross(r, v)
    h_norm = float(np.linalg.norm(h))
    e_vec = ((v_sq - MU_SUN / r_norm) * r - float(np.dot(r, v)) * v) / MU_SUN
    e = float(np.linalg.norm(e_vec))
    energy = 0.5 * v_sq - MU_SUN / r_norm
    a = -MU_SUN / (2.0 * energy) if abs(energy) > 1e-12 else float("inf")
    inc = math.degrees(math.acos(max(-1.0, min(1.0, float(h[2]) / max(h_norm, 1e-12)))))

    n_vec = np.array([-h[1], h[0], 0.0], dtype=float)
    n_norm = float(np.linalg.norm(n_vec))
    if n_norm > 1e-12:
        omega_node = math.degrees(math.acos(max(-1.0, min(1.0, float(n_vec[0]) / n_norm))))
        if n_vec[1] < 0:
            omega_node = 360.0 - omega_node
    else:
        omega_node = 0.0

    if n_norm > 1e-12 and e > 1e-8:
        arg_peri = math.degrees(
            math.acos(max(-1.0, min(1.0, float(np.dot(n_vec, e_vec)) / (n_norm * e))))
        )
        if e_vec[2] < 0:
            arg_peri = 360.0 - arg_peri
    elif e > 1e-8:
        arg_peri = math.degrees(math.atan2(float(e_vec[1]), float(e_vec[0]))) % 360.0
    else:
        arg_peri = 0.0

    if e > 1e-8:
        cos_nu = max(-1.0, min(1.0, float(np.dot(e_vec, r)) / (e * r_norm)))
        nu = math.acos(cos_nu)
        if float(np.dot(r, v)) < 0:
            nu = 2.0 * math.pi - nu
    else:
        nu = 0.0

    if 0.0 <= e < 1.0 and a > 0:
        sin_e = math.sqrt(max(0.0, 1.0 - e * e)) * math.sin(nu) / (1.0 + e * math.cos(nu))
        cos_e = (e + math.cos(nu)) / (1.0 + e * math.cos(nu))
        ecc_anom = math.atan2(sin_e, cos_e)
        mean_anom = math.degrees(ecc_anom - e * math.sin(ecc_anom)) % 360.0
    else:
        mean_anom = 0.0

    q = a * (1.0 - e) if math.isfinite(a) else None
    period_years = (a ** 1.5) if (math.isfinite(a) and a > 0) else None
    return {
        "a": float(a) if math.isfinite(a) else None,
        "e": float(e),
        "i": float(inc),
        "omega": float(arg_peri),
        "Omega": float(omega_node),
        "M0": float(mean_anom),
        "q": float(q) if q is not None else None,
        "period_years": float(period_years) if period_years is not None else None,
        "epoch_jd": float(epoch_jd),
    }


def _earth_heliocentric_ecl(times_jd: np.ndarray) -> np.ndarray:
    t = Time(times_jd, format="jd", scale="tdb")
    pos_e, _ = get_body_barycentric_posvel("earth", t)
    pos_s, _ = get_body_barycentric_posvel("sun", t)
    rel_eq = (pos_e.xyz - pos_s.xyz).to_value("AU")  # (3, N)
    return _eq_to_ecl(rel_eq).T  # (N, 3)


def _gauss_initial_states(
    times_jd: np.ndarray,
    los: np.ndarray,
    earth_pos: np.ndarray,
) -> List[Tuple[np.ndarray, np.ndarray]]:
    """Return candidate initial (r2, v2) states at middle epoch using Gauss's method."""
    i1, i2, i3 = 0, len(times_jd) // 2, len(times_jd) - 1
    t1, t2, t3 = times_jd[i1], times_jd[i2], times_jd[i3]
    rho1, rho2, rho3 = los[i1], los[i2], los[i3]
    R1, R2, R3 = earth_pos[i1], earth_pos[i2], earth_pos[i3]

    tau1 = GAUSS_K * (t1 - t2)
    tau3 = GAUSS_K * (t3 - t2)
    tau = tau3 - tau1
    if abs(tau) < 1e-12:
        return []

    p1 = np.cross(rho2, rho3)
    p2 = np.cross(rho1, rho3)
    p3 = np.cross(rho1, rho2)
    d0 = float(np.dot(rho1, p1))
    if abs(d0) < 1e-10:
        return []

    d_mat = np.array(
        [
            [np.dot(R1, p1), np.dot(R1, p2), np.dot(R1, p3)],
            [np.dot(R2, p1), np.dot(R2, p2), np.dot(R2, p3)],
            [np.dot(R3, p1), np.dot(R3, p2), np.dot(R3, p3)],
        ],
        dtype=float,
    )

    a_coef = (1.0 / d0) * (-d_mat[0, 1] * (tau3 / tau) + d_mat[1, 1] + d_mat[2, 1] * (tau1 / tau))
    b_coef = (1.0 / (6.0 * d0)) * (
        d_mat[0, 1] * (tau3 * tau3 - tau * tau) * (tau3 / tau)
        + d_mat[2, 1] * (tau * tau - tau1 * tau1) * (tau1 / tau)
    )
    e_dot = float(np.dot(R2, rho2))
    r2_sq = float(np.dot(R2, R2))

    # Gauss scalar polynomial in r2 (normalized with mu_gauss=1 since tau uses k)
    poly = [
        1.0,
        0.0,
        -(a_coef * a_coef + 2.0 * a_coef * e_dot + r2_sq),
        0.0,
        0.0,
        -2.0 * b_coef * (a_coef + e_dot),
        0.0,
        0.0,
        -(b_coef * b_coef),
    ]
    roots = np.roots(poly)
    candidates: List[Tuple[np.ndarray, np.ndarray]] = []
    for root in roots:
        if abs(root.imag) > 1e-6 or root.real <= 0.1 or root.real > 120.0:
            continue
        r2_mag = float(root.real)
        u_val = 1.0 / (r2_mag ** 3)
        rho2_mag = a_coef + b_coef * u_val
        if rho2_mag <= 0.01 or rho2_mag > 120.0:
            continue

        num1 = 6.0 * (d_mat[2, 0] * (tau1 / tau3) + d_mat[1, 0] * (tau / tau3)) * (r2_mag ** 3) + (
            tau * tau - tau3 * tau3
        ) * d_mat[2, 0]
        den1 = 6.0 * (r2_mag ** 3) + (tau * tau - tau3 * tau3)
        rho1_mag = (num1 / den1 - d_mat[0, 0]) / d0

        num3 = 6.0 * (d_mat[0, 2] * (tau3 / tau1) - d_mat[1, 2] * (tau / tau1)) * (r2_mag ** 3) + (
            tau * tau - tau1 * tau1
        ) * d_mat[0, 2]
        den3 = 6.0 * (r2_mag ** 3) + (tau * tau - tau1 * tau1)
        rho3_mag = (num3 / den3 - d_mat[2, 2]) / d0

        if rho1_mag <= 0.01 or rho3_mag <= 0.01:
            continue

        r1_vec = R1 + rho1_mag * rho1
        r2_vec = R2 + rho2_mag * rho2
        r3_vec = R3 + rho3_mag * rho3

        f1 = 1.0 - 0.5 * u_val * tau1 * tau1
        f3 = 1.0 - 0.5 * u_val * tau3 * tau3
        g1 = tau1 - (1.0 / 6.0) * u_val * (tau1 ** 3)
        g3 = tau3 - (1.0 / 6.0) * u_val * (tau3 ** 3)
        denom = f1 * g3 - f3 * g1
        if abs(denom) < 1e-12:
            continue
        # Convert d/dtau to d/dday by multiplying by GAUSS_K
        v2_vec = GAUSS_K * (-f3 * r1_vec + f1 * r3_vec) / denom
        candidates.append((r2_vec, v2_vec))

    return candidates


def estimate_orbit(tracklet: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """
    Perform Preliminary Orbit Determination (POD) on a sky-plane tracklet.

    Returns None when fewer than 3 valid unique observation epochs exist.
    When sufficient curved multi-epoch astrometry is provided, fits a heliocentric
    Keplerian orbit via Gauss's method + nonlinear least squares and propagates
    formal 1-sigma uncertainties and predicted ephemerides.
    """
    parsed: List[Tuple[float, float, float, str]] = []
    seen_jd = set()
    for obs in tracklet:
        if not obs.get("time"):
            continue
        try:
            jd = float(Time(obs["time"]).jd)
        except (TypeError, ValueError):
            continue
        if jd in seen_jd:
            continue
        ra = obs.get("ra")
        dec = obs.get("dec")
        if ra is None or dec is None:
            continue
        seen_jd.add(jd)
        parsed.append((jd, float(ra), float(dec), str(obs["time"])))

    if len(parsed) < 3:
        # Preserve time-span check for partial inputs without sky coordinates
        try:
            times = sorted({float(Time(obs["time"]).jd) for obs in tracklet if obs.get("time")})
        except (TypeError, ValueError):
            return None
        if len(times) < 3:
            return None
        hours = (times[-1] - times[0]) * 24.0
        return {
            "status": "insufficient_arc" if hours < 24 else "unavailable",
            "time_span_hours": hours,
            "observations_count": len(times),
            "note": "Sky coordinates (RA/Dec) required for orbit determination.",
            "estimated_elements": {"a": None, "e": None, "i": None},
        }

    parsed.sort(key=lambda row: row[0])
    times_jd = np.array([row[0] for row in parsed], dtype=float)
    ra_deg = np.array([row[1] for row in parsed], dtype=float)
    dec_deg = np.array([row[2] for row in parsed], dtype=float)
    hours = float((times_jd[-1] - times_jd[0]) * 24.0)

    # Kinematics summary
    c_start = SkyCoord(ra_deg[0], dec_deg[0], unit="deg")
    c_end = SkyCoord(ra_deg[-1], dec_deg[-1], unit="deg")
    ang_sep_arcsec = float(c_start.separation(c_end).arcsec)
    rate_arcsec_hr = ang_sep_arcsec / max(hours, 1e-6)
    pa_deg = float(c_start.position_angle(c_end).deg)

    los = np.stack([_los_vector_ecl(r, d) for r, d in zip(ra_deg, dec_deg)])
    earth_pos = _earth_heliocentric_ecl(times_jd)

    # Check non-collinearity via Gauss determinant
    mid = len(times_jd) // 2
    d0 = abs(float(np.dot(los[0], np.cross(los[mid], los[-1]))))
    if hours < 0.5 or d0 < 1e-9:
        return {
            "status": "insufficient_arc" if hours < 24 else "unavailable",
            "time_span_hours": hours,
            "observations_count": len(parsed),
            "angular_rate_arcsec_hour": rate_arcsec_hr,
            "position_angle_deg": pa_deg,
            "note": (
                "Observation arc too short or nearly collinear for unique Keplerian orbit determination."
            ),
            "estimated_elements": {"a": None, "e": None, "i": None},
        }

    seeds = _gauss_initial_states(times_jd, los, earth_pos)
    t_ref = times_jd[mid]

    def residual_fn(state: np.ndarray) -> np.ndarray:
        r_ref, v_ref = state[:3], state[3:]
        res = []
        for idx, t_obs in enumerate(times_jd):
            r_obj, _ = propagate_kepler(r_ref, v_ref, float(t_obs - t_ref))
            topovec = r_obj - earth_pos[idx]
            dist = float(np.linalg.norm(topovec))
            if dist > 1e-6:
                r_obj, _ = propagate_kepler(r_ref, v_ref, float(t_obs - t_ref - dist / C_AU_PER_DAY))
                topovec = r_obj - earth_pos[idx]
            pred_ra, pred_dec = _vec_to_radec(topovec)
            dra = ((pred_ra - ra_deg[idx] + 180.0) % 360.0 - 180.0) * math.cos(
                math.radians(dec_deg[idx])
            )
            ddec = pred_dec - dec_deg[idx]
            res.append(dra * 3600.0)
            res.append(ddec * 3600.0)
        return np.asarray(res, dtype=float)

    best_fit = None
    best_cost = float("inf")
    for r_seed, v_seed in seeds:
        x0 = np.concatenate([r_seed, v_seed])
        try:
            fit = least_squares(residual_fn, x0, method="lm", max_nfev=120)
        except Exception:
            continue
        elems = state_to_elements(fit.x[:3], fit.x[3:], t_ref)
        a_val, e_val = elems["a"], elems["e"]
        if a_val is None or not (0.2 <= a_val <= 60.0 and 0.0 <= e_val < 0.98):
            continue
        rms = float(np.sqrt(np.mean(fit.fun ** 2)))
        if rms < best_cost:
            best_cost = rms
            best_fit = (fit, elems, rms)

    if best_fit is None or best_cost > 15.0:
        return {
            "status": "insufficient_arc" if hours < 24 else "unavailable",
            "time_span_hours": hours,
            "observations_count": len(parsed),
            "angular_rate_arcsec_hour": rate_arcsec_hr,
            "position_angle_deg": pa_deg,
            "note": "No bound Keplerian orbit converged within physical tolerances.",
            "estimated_elements": {"a": None, "e": None, "i": None},
        }

    fit, elems, rms_arcsec = best_fit
    r_best, v_best = fit.x[:3], fit.x[3:]

    # Formal 1-sigma covariance propagation from Gauss-Newton Jacobian
    sigma_meas = max(rms_arcsec, 0.5)
    uncertainties = {"sigma_a": None, "sigma_e": None, "sigma_i": None}
    try:
        jtj = fit.jac.T @ fit.jac
        cov_state = np.linalg.pinv(jtj) * (sigma_meas ** 2)
        sens = np.zeros((3, 6), dtype=float)
        base_vec = np.array([elems["a"], elems["e"], elems["i"]], dtype=float)
        for j in range(6):
            eps = 1e-6 * max(1.0, abs(fit.x[j]))
            dx = np.zeros(6, dtype=float)
            dx[j] = eps
            pert = state_to_elements((fit.x + dx)[:3], (fit.x + dx)[3:], t_ref)
            if pert["a"] is not None:
                sens[:, j] = (np.array([pert["a"], pert["e"], pert["i"]]) - base_vec) / eps
        cov_elem = sens @ cov_state @ sens.T
        uncertainties = {
            "sigma_a": round(float(np.sqrt(max(0.0, cov_elem[0, 0]))), 5),
            "sigma_e": round(float(np.sqrt(max(0.0, cov_elem[1, 1]))), 5),
            "sigma_i": round(float(np.sqrt(max(0.0, cov_elem[2, 2]))), 4),
        }
    except Exception:
        pass

    # If formal uncertainty on semi-major axis exceeds 100%, mark as unconstrained
    if uncertainties["sigma_a"] is not None and elems["a"] and uncertainties["sigma_a"] / elems["a"] > 1.0:
        return {
            "status": "insufficient_arc" if hours < 24 else "unavailable",
            "time_span_hours": hours,
            "observations_count": len(parsed),
            "angular_rate_arcsec_hour": rate_arcsec_hr,
            "position_angle_deg": pa_deg,
            "note": "Orbital semi-major axis unconstrained by current observation arc.",
            "estimated_elements": {"a": None, "e": None, "i": None},
        }

    # Per-observation O-C residuals
    residuals = []
    vec_res = fit.fun.reshape(-1, 2)
    for idx, row in enumerate(parsed):
        dra_arcsec, ddec_arcsec = float(vec_res[idx, 0]), float(vec_res[idx, 1])
        residuals.append(
            {
                "time": row[3],
                "ra_residual_arcsec": round(dra_arcsec, 4),
                "dec_residual_arcsec": round(ddec_arcsec, 4),
                "total_residual_arcsec": round(float(math.hypot(dra_arcsec, ddec_arcsec)), 4),
            }
        )

    # 24-hour forward ephemeris prediction
    pred_jd = float(times_jd[-1] + 1.0)
    earth_pred = _earth_heliocentric_ecl(np.array([pred_jd]))[0]
    r_pred, _ = propagate_kepler(r_best, v_best, pred_jd - t_ref)
    pred_ra, pred_dec = _vec_to_radec(r_pred - earth_pred)
    heliocentric_dist = float(np.linalg.norm(r_best))
    geocentric_dist = float(np.linalg.norm(r_best - earth_pos[mid]))

    # Sample 64 points along full orbit for 3D visualization
    period_days = (elems["period_years"] or 1.0) * 365.25
    sample_dts = np.linspace(0.0, min(period_days, 365.25 * 10.0), 64)
    trajectory_au = []
    for dt in sample_dts:
        r_pt, _ = propagate_kepler(r_best, v_best, float(dt))
        trajectory_au.append([round(float(v), 5) for v in r_pt])

    return {
        "status": "preliminary_orbit",
        "solver": "Gauss POD + Keplerian NLLS",
        "frame": "Heliocentric Mean Ecliptic J2000",
        "time_span_hours": round(hours, 4),
        "observations_count": len(parsed),
        "angular_rate_arcsec_hour": round(rate_arcsec_hr, 4),
        "position_angle_deg": round(pa_deg, 2),
        "rms_arcsec": round(rms_arcsec, 4),
        "heliocentric_distance_au": round(heliocentric_dist, 4),
        "geocentric_distance_au": round(geocentric_dist, 4),
        "estimated_elements": {
            "a": round(elems["a"], 5),
            "e": round(elems["e"], 5),
            "i": round(elems["i"], 4),
            "omega": round(elems["omega"], 4),
            "Omega": round(elems["Omega"], 4),
            "M0": round(elems["M0"], 4),
            "q": round(elems["q"], 5),
            "period_years": round(elems["period_years"], 4),
            "epoch_jd": round(elems["epoch_jd"], 6),
        },
        "uncertainties": uncertainties,
        "residuals": residuals,
        "prediction_24h": {
            "time_utc": Time(pred_jd, format="jd").isot + "Z",
            "ra_deg": round(pred_ra, 6),
            "dec_deg": round(pred_dec, 6),
        },
        "trajectory_au": trajectory_au,
        "note": "Preliminary two-body Keplerian fit; independent follow-up astrometry required.",
    }
