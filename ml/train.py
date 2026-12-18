"""CPU reference training. Defaults to simulated examples. Reviewed partitions can be supplied."""

import argparse
import hashlib
import json
from pathlib import Path

import numpy as np
import torch
from astrax_engine.detection.inference import LABELS, features
from sklearn.metrics import (
    classification_report,
    confusion_matrix,
    precision_recall_curve,
)
from torch import nn


class CutoutNet(nn.Module):
    def __init__(self):
        super().__init__()
        self.encoder = nn.Sequential(
            nn.Conv2d(3, 16, 3, padding=1),
            nn.ReLU(),
            nn.MaxPool2d(2),
            nn.Conv2d(16, 32, 3, padding=1),
            nn.ReLU(),
        )
        self.pool = nn.AvgPool2d(4, stride=2)
        self.head = nn.Sequential(
            nn.Linear(32 * 9 + 2, 48), nn.ReLU(), nn.Linear(48, len(LABELS))
        )

    def forward(self, image, aux):
        embedding = self.pool(self.encoder(image)).flatten(1)
        return self.head(torch.cat([embedding, aux], 1))


def examples(seed, n):
    rng = np.random.default_rng(seed)
    y, x = np.mgrid[-8:9, -8:9]
    rows = []
    for i in range(n):
        label = i % 7
        a = rng.uniform(5, 24)
        dx, dy = rng.uniform(-0.5, 0.5, 2)
        r = (x - dx) ** 2 + (y - dy) ** 2
        psf = a * np.exp(-r / (2 * rng.uniform(1, 1.6) ** 2))
        science, ref = rng.normal(size=(2, 17, 17))
        if label == 0:
            science += psf
        if label == 1:
            science += psf
            ref += psf
        if label == 2:
            galaxy = a * np.exp(-r / 15)
            science += galaxy
            ref += galaxy
        if label == 3:
            science += a * np.exp(-r / 0.6)
        if label == 4:
            science += a * np.exp(-((x - y) ** 2) / 2)
        if label == 5:
            science[8, 8] += a
            ref[8, 8] += a
        if label == 6:
            science += a * (x > 3)
        rows.append((*features(science, ref, rng.uniform(0, 8)), label))
    return tuple(torch.tensor(np.stack(values)) for values in zip(*rows))


def train():
    parser = argparse.ArgumentParser()
    parser.add_argument("--reviewed", type=Path)
    parser.add_argument("--transfer", type=Path)
    parser.add_argument("--out", type=Path, default=Path("outputs/v1"))
    args = parser.parse_args()
    torch.manual_seed(42)
    torch.set_num_threads(2)
    model = CutoutNet()
    if args.transfer:
        model.encoder.load_state_dict(
            torch.load(args.transfer, weights_only=True, map_location="cpu")
        )
    if args.reviewed:
        from ml.reviewed import partitions

        train_set, val_set, test_set = partitions(args.reviewed)
        x, a, y = map(torch.from_numpy, train_set)
        vx, va, vy = map(torch.from_numpy, val_set)
        tx, ta, ty = map(torch.from_numpy, test_set)
    else:
        x, a, y = examples(42, 2100)
        vx, va, vy = examples(43, 420)
        tx, ta, ty = examples(44, 420)
    loss = nn.CrossEntropyLoss(weight=len(y) / torch.bincount(y).float() / 7)
    optimizer = torch.optim.AdamW(model.parameters(), lr=0.003)
    for epoch in range(8):
        for ids in torch.randperm(len(y)).split(64):
            crop = torch.rot90(x[ids], epoch % 4, (-1, -2))
            optimizer.zero_grad()
            loss(model(crop, a[ids]), y[ids]).backward()
            optimizer.step()
    model.eval()
    with torch.no_grad():
        val = model(vx, va)
        temp = min(np.arange(0.5, 3.05, 0.05), key=lambda t: loss(val / t, vy).item())
        probs = (model(tx, ta) / temp).softmax(1).numpy()
    out = args.out
    out.mkdir(parents=True, exist_ok=True)
    torch.save(model.encoder.state_dict(), out / "encoder.pt")
    torch.save(model.state_dict(), out / "model.pt")
    path = out / "classifier.onnx"
    torch.onnx.export(
        model,
        (tx[:1], ta[:1]),
        path,
        input_names=["image", "aux"],
        output_names=["logits"],
        dynamic_axes={k: {0: "batch"} for k in ("image", "aux", "logits")},
        opset_version=17,
        dynamo=False,
    )
    predicted = probs.argmax(1)
    precision, recall, _ = precision_recall_curve(ty.numpy() == 0, probs[:, 0])
    report = dict(
        domain="reviewed" if args.reviewed else "synthetic",
        dataset_sha256=hashlib.sha256(args.reviewed.read_bytes()).hexdigest()
        if args.reviewed
        else None,
        train_seed=42,
        validation_seed=None if args.reviewed else 43,
        test_seed=None if args.reviewed else 44,
        temperature=temp,
        labels=LABELS,
        sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
        confusion=confusion_matrix(ty, predicted).tolist(),
        metrics=classification_report(
            ty, predicted, target_names=LABELS, output_dict=True, zero_division=0
        ),
        moving_pr=[precision.tolist(), recall.tolist()],
    )
    (out / "model.json").write_text(json.dumps(report, indent=2))
    # Grad-CAM for one held-out moving source.
    idx = int(torch.where(ty == 0)[0][0])
    activation = model.encoder(tx[idx : idx + 1])
    activation.retain_grad()
    model.head(torch.cat([model.pool(activation).flatten(1), ta[idx : idx + 1]], 1))[
        0, 0
    ].backward()
    cam = (activation.grad.mean((2, 3), keepdim=True) * activation).sum(1).relu()
    np.save(out / "gradcam.npy", cam.detach().numpy())
    from astrax_engine.detection.inference import Classifier

    np.testing.assert_allclose(
        Classifier(out)(tx[:8].numpy(), ta[:8].numpy()), probs[:8], atol=1e-5
    )
    print("ONNX parity passed", report["metrics"]["accuracy"])


if __name__ == "__main__":
    train()
