from pathlib import Path

import numpy as np
from astropy.io import fits


def sample_frames(folder: Path):
    folder.mkdir(parents=True)
    rng = np.random.default_rng(42)
    y, x = np.indices((128, 128))
    for i in range(6):
        data = rng.normal(100, 2, x.shape)
        for u, v in [(22, 20), (80, 95), (103, 22), (38 + 4 * i, 50 + i)]:
            data += 100 * np.exp(-((x - u) ** 2 + (y - v) ** 2) / 3.2)
        fits.writeto(
            folder / f"demo-{i}.fits",
            data.astype("f"),
            fits.Header({"DATE-OBS": f"2025-01-01T00:0{i}:00", "SYNTH": True}),
        )
