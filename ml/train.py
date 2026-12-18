"""CPU reference training with Residual SE-CNN. Defaults to simulated examples; reviewed partitions or MLflow tracking can be supplied."""

import argparse
import hashlib
import json
import os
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


class SEBlock(nn.Module):
    """Squeeze-and-Excitation channel attention."""

    def __init__(self, channels: int, reduction: int = 4):
        super().__init__()
        self.pool = nn.AdaptiveAvgPool2d(1)
        self.fc = nn.Sequential(
            nn.Linear(channels, max(4, channels // reduction)),
            nn.SiLU(),
            nn.Linear(max(4, channels // reduction), channels),
            nn.Sigmoid(),
        )

    def forward(self, x):
        b, c, _, _ = x.shape
        scale = self.fc(self.pool(x).view(b, c)).view(b, c, 1, 1)
        return x * scale


class ResidualBlock(nn.Module):
    def __init__(self, in_ch: int, out_ch: int):
        super().__init__()
        self.conv = nn.Sequential(
            nn.Conv2d(in_ch, out_ch, 3, padding=1, bias=False),
            nn.BatchNorm2d(out_ch),
            nn.SiLU(),
            nn.Conv2d(out_ch, out_ch, 3, padding=1, bias=False),
            nn.BatchNorm2d(out_ch),
        )
        self.se = SEBlock(out_ch)
        self.skip = (
            nn.Identity()
            if in_ch == out_ch
            else nn.Sequential(
                nn.Conv2d(in_ch, out_ch, 1, bias=False),
                nn.BatchNorm2d(out_ch),
            )
        )
        self.act = nn.SiLU()

    def forward(self, x):
        return self.act(self.se(self.conv(x)) + self.skip(x))


class CutoutNet(nn.Module):
    """Multi-scale Residual SE-CNN combining 17x17 cutout context with auxiliary kinematics."""

    def __init__(self):
        super().__init__()
        self.encoder = nn.Sequential(
            ResidualBlock(3, 24),
            nn.MaxPool2d(2),  # 17 -> 8
            ResidualBlock(24, 48),
        )
        self.pool = nn.AvgPool2d(4, stride=2)  # 8 -> 3x3
        self.aux_mlp = nn.Sequential(
            nn.Linear(2, 16),
            nn.SiLU(),
        )
        self.head = nn.Sequential(
            nn.Linear(48 * 9 + 16, 64),
            nn.SiLU(),
            nn.Dropout(0.15),
            nn.Linear(64, len(LABELS)),
        )

    def forward(self, image, aux):
        embedding = self.pool(self.encoder(image)).flatten(1)
        aux_feat = self.aux_mlp(aux)
        return self.head(torch.cat([embedding, aux_feat], 1))


def examples(seed: int, n: int):
    rng = np.random.default_rng(seed)
    y, x = np.mgrid[-8:9, -8:9]
    rows = []
    for i in range(n):
        label = i % 7
        # Cover faint (SNR ~3.2) through bright (SNR ~24) regimes plus sky clutter
        a = rng.uniform(3.2, 24.0)
        dx, dy = rng.uniform(-0.7, 0.7, 2)
        r = (x - dx) ** 2 + (y - dy) ** 2
        sigma_psf = rng.uniform(1.0, 1.65)
        psf = a * np.exp(-r / (2 * sigma_psf ** 2))
        science, ref = rng.normal(scale=1.0, size=(2, 17, 17))
        # Optional static background star/nebula gradient
        if rng.random() < 0.45:
            gx, gy = rng.uniform(-5, 5, 2)
            bg = rng.uniform(1.5, 10.0) * np.exp(-((x - gx) ** 2 + (y - gy) ** 2) / rng.uniform(6, 18))
            science += bg
            ref += bg

        if label == 0:  # moving
            science += psf
            if rng.random() < 0.2:
                # Trailing reference dipole at random offset
                ox, oy = rng.uniform(3.0, 6.0, 2) * rng.choice([-1, 1], 2)
                ref += a * np.exp(-((x - ox) ** 2 + (y - oy) ** 2) / (2 * sigma_psf ** 2))
        elif label == 1:  # star
            science += psf
            ref += psf * rng.uniform(0.92, 1.08)
        elif label == 2:  # galaxy
            galaxy = a * np.exp(-r / rng.uniform(10.0, 22.0))
            science += galaxy
            ref += galaxy * rng.uniform(0.94, 1.06)
        elif label == 3:  # cosmic_ray
            cr_sigma = rng.uniform(0.35, 0.65)
            science += a * np.exp(-r / (2 * cr_sigma ** 2))
        elif label == 4:  # streak
            theta = rng.uniform(0, np.pi)
            dist = (x - dx) * np.sin(theta) - (y - dy) * np.cos(theta)
            science += a * np.exp(-(dist ** 2) / rng.uniform(0.8, 2.2))
        elif label == 5:  # hot_pixel
            hx, hy = int(round(8 + rng.uniform(-1, 1))), int(round(8 + rng.uniform(-1, 1)))
            science[hy, hx] += a * rng.uniform(1.0, 1.8)
            if rng.random() < 0.7:
                ref[hy, hx] += a * rng.uniform(0.7, 1.3)
        elif label == 6:  # artifact (edge step / bleed)
            edge_pos = rng.uniform(1.5, 5.5)
            if rng.random() < 0.5:
                science += a * (x > edge_pos)
            else:
                science[8, :] += a * 0.7
        rows.append((*features(science, ref, rng.uniform(0, 8)), label))
    return tuple(torch.tensor(np.stack(values)) for values in zip(*rows))


def _maybe_log_mlflow(args, report: dict, out: Path):
    tracking_uri = os.getenv("MLFLOW_TRACKING_URI")
    if not tracking_uri:
        return
    try:
        import mlflow

        mlflow.set_tracking_uri(tracking_uri)
        mlflow.set_experiment("astrax-cutout-classifier")
        with mlflow.start_run(run_name=out.name):
            mlflow.log_params(
                {
                    "domain": report["domain"],
                    "epochs": args.epochs,
                    "batch_size": args.batch_size,
                    "lr": args.lr,
                    "temperature": report["temperature"],
                }
            )
            mlflow.log_metrics(
                {
                    "accuracy": float(report["metrics"]["accuracy"]),
                    "moving_f1": float(report["metrics"]["moving"]["f1-score"]),
                    "moving_precision": float(report["metrics"]["moving"]["precision"]),
                    "moving_recall": float(report["metrics"]["moving"]["recall"]),
                }
            )
            mlflow.log_artifact(str(out / "model.json"))
            mlflow.log_artifact(str(out / "classifier.onnx"))
    except Exception as exc:
        print(f"MLflow logging skipped: {exc}")


def train():
    parser = argparse.ArgumentParser()
    parser.add_argument("--reviewed", type=Path)
    parser.add_argument("--transfer", type=Path)
    parser.add_argument("--out", type=Path, default=Path("outputs/v1"))
    parser.add_argument("--epochs", type=int, default=16)
    parser.add_argument("--batch-size", type=int, default=64)
    parser.add_argument("--lr", type=float, default=0.0025)
    args = parser.parse_args()

    torch.manual_seed(42)
    torch.set_num_threads(2)
    model = CutoutNet()
    if args.transfer and args.transfer.exists():
        try:
            model.encoder.load_state_dict(
                torch.load(args.transfer, weights_only=True, map_location="cpu")
            )
        except Exception as exc:
            print(f"Transfer warm-start skipped (architecture mismatch): {exc}")

    if args.reviewed:
        from ml.reviewed import partitions

        train_set, val_set, test_set = partitions(args.reviewed)
        x, a, y = map(torch.from_numpy, train_set)
        vx, va, vy = map(torch.from_numpy, val_set)
        tx, ta, ty = map(torch.from_numpy, test_set)
    else:
        x, a, y = examples(42, 4200)
        vx, va, vy = examples(43, 840)
        tx, ta, ty = examples(44, 840)

    class_weights = len(y) / torch.bincount(y).float() / len(LABELS)
    loss_fn = nn.CrossEntropyLoss(weight=class_weights, label_smoothing=0.02)
    optimizer = torch.optim.AdamW(model.parameters(), lr=args.lr, weight_decay=1e-4)
    scheduler = torch.optim.lr_scheduler.CosineAnnealingLR(optimizer, T_max=args.epochs)

    model.train()
    for epoch in range(args.epochs):
        for ids in torch.randperm(len(y)).split(args.batch_size):
            crop = torch.rot90(x[ids], epoch % 4, (-1, -2))
            if (epoch // 4) % 2 == 1:
                crop = torch.flip(crop, (-1,))
            optimizer.zero_grad()
            loss_fn(model(crop, a[ids]), y[ids]).backward()
            optimizer.step()
        scheduler.step()

    model.eval()
    with torch.no_grad():
        val_logits = model(vx, va)
        ce_eval = nn.CrossEntropyLoss()
        temp = float(
            min(
                np.arange(0.5, 3.05, 0.05),
                key=lambda t: ce_eval(val_logits / float(t), vy).item(),
            )
        )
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
        architecture="CutoutNet-ResSE-v2",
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
    emb = model.pool(activation).flatten(1)
    aux_feat = model.aux_mlp(ta[idx : idx + 1])
    model.head(torch.cat([emb, aux_feat], 1))[0, 0].backward()
    cam = (activation.grad.mean((2, 3), keepdim=True) * activation).sum(1).relu()
    np.save(out / "gradcam.npy", cam.detach().numpy())

    from astrax_engine.detection.inference import Classifier

    np.testing.assert_allclose(
        Classifier(out)(tx[:8].numpy(), ta[:8].numpy()), probs[:8], atol=1e-5
    )
    _maybe_log_mlflow(args, report, out)
    print("ONNX parity passed", report["metrics"]["accuracy"])


if __name__ == "__main__":
    train()
