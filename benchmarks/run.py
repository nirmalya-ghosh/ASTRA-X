"""Paired injection recovery on a single fixed DSS plate. Run from repo root."""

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
from scipy.ndimage import maximum_filter
from scipy.optimize import linear_sum_assignment

URL = "https://raw.githubusercontent.com/astropy/astropy-data/gh-pages/tutorials/FITS-images/HorseHead.fits"
SHA = "c4bcc0bccbadf1488e4e361c0d8f04255dc344ff401fd4827139b3354eafe863"
N = 16
RADIUS = 3


def field():
    path = Path("outputs/field.fits")
    path.parent.mkdir(exist_ok=True)
    if not path.exists():
        urllib.request.urlretrieve(URL, path)
    if hashlib.sha256(path.read_bytes()).hexdigest() != SHA:
        raise ValueError("Unexpected DSS plate checksum")
    data, header = fits.getdata(path, header=True)
    return data[300:556, 300:556].astype(float), WCS(header).celestial


def sequence():
    sky, wcs = field()
    sky = (sky - np.median(sky)) / np.std(sky) * 4
    rng = np.random.default_rng(822)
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


def detect(method, image, ref, model):
    if method == "Threshold":
        return peaks(image, 5)
    if method == "DAOStarFinder":
        return detect_sources("", data=image)
    diff = image - ref
    if method == "Difference":
        return peaks(diff, 5 * np.sqrt(2))
    proposals = peaks(diff, 3.5 * np.sqrt(2))
    inputs = []
    coords = []
    for d in proposals:
        u, v = int(d["x"]), int(d["y"])
        if not 8 <= u < 248 or not 8 <= v < 248:
            continue
        s = np.s_[v - 8 : v + 9, u - 8 : u + 9]
        base = np.median(ref[s])
        inputs.append(features(image[s] - base, ref[s] - base, 0))
        coords.append(d)
    if not inputs:
        return []
    prob = model(*[np.stack(a) for a in zip(*inputs)])[:, 0]
    if method == "CNN proposals":
        return [d for d, p in zip(coords, prob) if p >= 0.5]
    dao = detect_sources("", data=diff, threshold_sigma=3.5)
    return [
        d
        for d, p in zip(coords, prob)
        if p >= 0.5
        or (
            p >= 0.15
            and any(np.hypot(q["x"] - d["x"], q["y"] - d["y"]) <= 2 for q in dao)
        )
    ]


def run():
    ref, frames, wcs = sequence()
    model = Classifier("outputs/v1")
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
                    wcs.pixel_to_world(*(xy + 300)) for xy in [coords[r], targets[c]]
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
    )
    Path("frontend/src/app/benchmarks").mkdir(exist_ok=True, parents=True)
    Path("frontend/src/app/benchmarks/results.json").write_text(
        json.dumps(report, indent=2)
    )
    for row in results:
        print(row["method"], row["tp"], row["fp"], row["fn"])


if __name__ == "__main__":
    run()
