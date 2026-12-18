"""Measurements for registered images with optional synthetic-domain classification."""

import numpy as np
from astropy.stats import sigma_clipped_stats
from astropy.wcs import WCS

from ..detection.inference import LABELS, Classifier, features
from ..detection.sources import detect_sources
from ..io.fits_loader import FITSLoader
from .photometry import measure_aperture_photometry


def measure(frame, fwhm, threshold):
    image = FITSLoader(memmap=False).load_data(frame.file_path)
    sources = detect_sources(
        frame.file_path, data=image, fwhm=fwhm, threshold_sigma=threshold
    )
    if not sources:
        return image, sources
    positions = [(s["x"], s["y"]) for s in sources]
    phot = measure_aperture_photometry(image, positions)
    for s, row in zip(sources, phot):
        s["snr"] = row["snr"] if np.isfinite(row["snr"]) else 0
        s["flux"] = row["net_flux"] if np.isfinite(row["net_flux"]) else None
        s["mag"] = row["inst_mag"] if np.isfinite(row["inst_mag"]) else None
        s["detection_method"] = "DAOStarFinder"
    if (frame.header_json or {}).get("CTYPE1"):
        try:
            wcs = WCS(frame.header_json).celestial
            if wcs.has_celestial:
                sky = wcs.pixel_to_world(*np.array(positions).T).icrs
                for s, ra, dec in zip(sources, sky.ra.deg, sky.dec.deg):
                    if np.isfinite(ra + dec):
                        s.update(ra=float(ra), dec=float(dec))
        except (TypeError, ValueError, AttributeError):
            for s in sources:
                s["wcs_warning"] = "Invalid celestial WCS"
    return image, sources


def cutout_batches(frames, candidates):
    """Use a distant frame as a reference. Keep model outputs separate from ranks."""
    loader = FITSLoader(memmap=False)
    for i, f in enumerate(frames):
        rows = [c for c in candidates if c.frame_id == f.id]
        if not rows:
            continue
        image = loader.load_data(f.file_path)
        reference = loader.load_data(frames[-1 if i < len(frames) / 2 else 0].file_path)
        if image.shape != reference.shape:
            continue
        _, _, std = sigma_clipped_stats(image)
        if not np.isfinite(std) or std <= 0:
            continue
        crops = []
        selected = []
        for c in rows:
            x, y = round(c.x_centroid), round(c.y_centroid)
            if not (8 <= x < image.shape[1] - 8 and 8 <= y < image.shape[0] - 8):
                continue
            cut = np.s_[y - 8 : y + 9, x - 8 : x + 9]
            a, b = image[cut], reference[cut]
            if not np.isfinite(a + b).all():
                continue
            crops.append(
                features(
                    (a - np.median(a)) / std,
                    (b - np.median(b)) / std,
                    c.motion_speed or 0,
                )
            )
            selected.append(c)
        if not crops:
            continue
        yield selected, crops


def classify(frames, candidates, directory):
    model = Classifier(directory)
    for selected, crops in cutout_batches(frames, candidates):
        scores = model(*[np.stack(batch) for batch in zip(*crops)])
        for c, score in zip(selected, scores):
            c.metadata_json = {
                **c.metadata_json,
                "synthetic_model_scores": dict(zip(LABELS, score.tolist())),
            }
    return model.meta["sha256"]
