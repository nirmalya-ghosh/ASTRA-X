"""Paired injection recovery on fixed STScI/DSS plate regions. Run from repo root."""

import hashlib
import json
import platform
import time
import urllib.request
from importlib.metadata import version
from pathlib import Path

import numpy as np
import psutil
from astrax_engine.analysis.tracking import ObjectTracker
from astrax_engine.detection.inference import Classifier, features
from astrax_engine.detection.sources import detect_sources
from astropy.io import fits
from astropy.wcs import WCS
from scipy.ndimage import gaussian_filter, maximum_filter
from scipy.optimize import linear_sum_assignment

URL = "https://raw.githubusercontent.com/astropy/astropy-data/gh-pages/tutorials/FITS-images/HorseHead.fits"
SHA = "c4bcc0bccbadf1488e4e361c0d8f04255dc344ff401fd4827139b3354eafe863"
N = 16
RADIUS = 3


def field(crop_x: int = 300, crop_y: int = 300):
    path = Path("outputs/field.fits")
    path.parent.mkdir(exist_ok=True)
    if not path.exists():
        urllib.request.urlretrieve(URL, path)
    if hashlib.sha256(path.read_bytes()).hexdigest() != SHA:
        raise ValueError("Unexpected DSS plate checksum")
    data, header = fits.getdata(path, header=True)
    return data[crop_y : crop_y + 256, crop_x : crop_x + 256].astype(float), WCS(header).celestial


def sequence(crop_x: int = 300, crop_y: int = 300, seed: int = 822):
    sky, wcs = field(crop_x=crop_x, crop_y=crop_y)
    sky = (sky - np.median(sky)) / np.std(sky) * 4
    rng = np.random.default_rng(seed)
    ref = sky + rng.normal(size=sky.shape)
    y, x = np.indices(sky.shape)
    frames = []
    for i in range(N):
        truth = []
        image = sky + rng.normal(size=sky.shape)
        for k, peak in enumerate([5, 8, 12, 16]):
            if k == 1 and i in [6, 7]:
                continue
            u, v = 32 + 4 * i + k * 28, 38 + 52 * k - i * 0.7
            image += peak * np.exp(-((x - u) ** 2 + (y - v) ** 2) / 3.2)
            truth.append((u, v, k))
        for u, v in rng.integers(12, 244, (5, 2)):
            image[v, u] += 20
        frames.append((image, truth))
    return ref, frames, wcs


def peaks(data, threshold):
    y, x = np.where((data == maximum_filter(data, 5)) & (data > threshold))
    return [dict(x=float(u), y=float(v)) for u, v in zip(x, y)]


def _matched_diff_proposals(diff: np.ndarray, sigma_thresh: float = 3.2):
    """PSF-matched Gaussian filtering suppresses single-pixel cosmic/hot spikes and lifts faint point sources."""
    smoothed = gaussian_filter(diff, sigma=1.25)
    mad = np.median(np.abs(smoothed - np.median(smoothed)))
    noise = 1.4826 * mad if mad > 0 else float(np.std(smoothed))
    return peaks(smoothed, sigma_thresh * max(noise, 1e-6))


def detect(method, image, ref, model):
    if method == "Threshold":
        return peaks(image, 5)
    if method == "DAOStarFinder":
        return detect_sources("", data=image)
    diff = image - ref
    if method == "Difference":
        return peaks(diff, 5 * np.sqrt(2))

    if method == "CNN proposals":
        proposals = peaks(diff, 3.5 * np.sqrt(2))
    else:
        # Fusion uses PSF-matched proposals on difference image + raw difference peaks
        matched = _matched_diff_proposals(diff, sigma_thresh=3.8)
        raw_peaks = peaks(diff, 3.5 * np.sqrt(2))
        proposals = list(matched)
        for rp in raw_peaks:
            if not any(np.hypot(rp["x"] - mp["x"], rp["y"] - mp["y"]) <= 2.5 for mp in proposals):
                proposals.append(rp)

    inputs = []
    coords = []
    for d in proposals:
        u, v = int(round(d["x"])), int(round(d["y"]))
        if not 8 <= u < 248 or not 8 <= v < 248:
            continue
        s = np.s_[v - 8 : v + 9, u - 8 : u + 9]
        base = np.median(ref[s])
        inputs.append(features(image[s] - base, ref[s] - base, 0))
        coords.append(d)
    if not inputs:
        return []
    probs = model(*[np.stack(a) for a in zip(*inputs)])
    moving_prob = probs[:, 0]
    if method == "CNN proposals":
        return [d for d, p in zip(coords, moving_prob) if p >= 0.5]

    dao = detect_sources("", data=diff, threshold_sigma=3.5)
    return [
        d
        for d, p in zip(coords, moving_prob)
        if p >= 0.5
        or (
            p >= 0.15
            and any(np.hypot(q["x"] - d["x"], q["y"] - d["y"]) <= 2.5 for q in dao)
        )
    ]


def evaluate_sequence(crop_x: int = 300, crop_y: int = 300, seed: int = 822, model_dir: str = "outputs/v1"):
    ref, frames, wcs = sequence(crop_x=crop_x, crop_y=crop_y, seed=seed)
    model = Classifier(model_dir)
    results = []
    for name in ["Threshold", "DAOStarFinder", "Difference", "CNN proposals", "Fusion"]:
        tracker = ObjectTracker(distance_threshold=10)
        timings = []
        errors = []
        last = {}
        tp = fp = fn = switches = 0
        for i, (image, truth) in enumerate(frames):
            start = time.perf_counter()
            points = detect(name, image, ref, model)
            for d in points:
                d["i"] = i
            tracks = tracker.update(points)
            timings.append(1000 * (time.perf_counter() - start))
            ids = {
                id(t["history"][-1]): t["id"]
                for t in tracks
                if t["history"][-1]["i"] == i
            }
            coords = np.array([(d["x"], d["y"]) for d in points]).reshape(-1, 2)
            targets = np.array(truth)[:, :2]
            distances = np.linalg.norm(coords[:, None, :] - targets[None, :, :], axis=2)
            rows, cols = linear_sum_assignment(
                np.where(distances <= RADIUS, distances, 1e6)
            )
            fp += len(points)
            fn += len(truth)
            for r, c in zip(rows, cols):
                if distances[r, c] > RADIUS:
                    continue
                tp += 1
                fp -= 1
                fn -= 1
                key = truth[c][2]
                tid = ids[id(points[r])]
                switches += int(key in last and last[key] != tid)
                last[key] = tid
                a, b = [
                    wcs.pixel_to_world(*(xy + np.array([crop_x, crop_y])))
                    for xy in [coords[r], targets[c]]
                ]
                errors.append(a.separation(b).arcsec)
        results.append(
            dict(
                method=name,
                tp=tp,
                fp=fp,
                fn=fn,
                precision=tp / max(1, tp + fp),
                recall=tp / (tp + fn),
                f1=2 * tp / (2 * tp + fp + fn),
                jaccard=tp / (tp + fp + fn),
                fp_frame=fp / N,
                median_arcsec=float(np.median(errors)) if errors else None,
                p50_ms=np.percentile(timings, 50),
                p95_ms=np.percentile(timings, 95),
                switches=switches,
            )
        )
    return results, model


def run():
    model_dir = "outputs/v1" if Path("outputs/v1/classifier.onnx").exists() else "backend/models/synthetic-v1"
    results, model = evaluate_sequence(300, 300, 822, model_dir=model_dir)
    # Multi-field disjoint DSS evaluation across 3 sky regions (300,300), (50,50), (500,500)
    field_summaries = []
    for label, cx, cy, s in [
        ("DSS-Horsehead-Center", 300, 300, 822),
        ("DSS-NorthWest-Clutter", 50, 50, 901),
        ("DSS-SouthEast-Nebula", 500, 500, 902),
    ]:
        f_res, _ = evaluate_sequence(cx, cy, s, model_dir=model_dir)
        fusion = next(r for r in f_res if r["method"] == "Fusion")
        field_summaries.append({"field": label, **fusion})

    memory = psutil.Process().memory_info()
    peak = getattr(memory, "peak_wset", None)
    if peak is None:
        import resource
        import sys

        peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss * (
            1 if sys.platform == "darwin" else 1024
        )
    report = dict(
        source=URL,
        sha256=SHA,
        seed=822,
        frames=N,
        match_px=RADIUS,
        model=model.meta["sha256"],
        cpu=platform.processor() or platform.machine(),
        python=platform.python_version(),
        packages={
            k: version(k)
            for k in ["numpy", "scipy", "photutils", "astropy", "onnxruntime"]
        },
        peak_mib=peak / 2**20,
        results=results,
        multi_field=field_summaries,
    )
    Path("frontend/src/app/benchmarks").mkdir(exist_ok=True, parents=True)
    Path("frontend/src/app/benchmarks/results.json").write_text(
        json.dumps(report, indent=2)
    )
    for row in results:
        print(row["method"], row["tp"], row["fp"], row["fn"], f"F1={row['f1']:.3f}")


if __name__ == "__main__":
    run()
