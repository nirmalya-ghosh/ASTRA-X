"""Inference contract for normalized 17x17 science and reference cutouts."""

import hashlib, json
from pathlib import Path
import numpy as np
from scipy.special import softmax

LABELS = ["moving", "star", "galaxy", "cosmic_ray", "streak", "hot_pixel", "artifact"]


def features(science, reference, speed):
    diff = science - reference
    return np.stack((science, reference, diff)).astype("f"), np.array(
        [speed / 10, diff[6:11, 6:11].sum() / 100], dtype="f"
    )


class Classifier:
    def __init__(self, directory):
        import onnxruntime as ort

        folder = Path(directory)
        self.meta = json.loads((folder / "model.json").read_text())
        raw = (folder / "classifier.onnx").read_bytes()
        if (
            hashlib.sha256(raw).hexdigest() != self.meta["sha256"]
            or self.meta["labels"] != LABELS
        ):
            raise ValueError("Inconsistent model bundle")
        options = ort.SessionOptions()
        options.intra_op_num_threads = 1
        self.session = ort.InferenceSession(
            raw, options, providers=["CPUExecutionProvider"]
        )

    def __call__(self, image, aux):
        logits = self.session.run(None, dict(image=image, aux=aux))[0]
        return softmax(logits / self.meta["temperature"], axis=1)
