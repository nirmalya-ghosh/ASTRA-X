"""Human-in-the-loop ML Operations API: model metrics, review coverage, and Grad-CAM attribution."""

import json
from pathlib import Path

import numpy as np
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Candidate, Frame, get_session

router = APIRouter()

BUNDLE_DIR = Path(__file__).resolve().parents[3] / "models" / "synthetic-v1"


@router.get("/status")
async def ml_status(session: AsyncSession = Depends(get_session)):
    """Return active ONNX model metadata plus human-in-the-loop review label counts."""
    meta = {}
    meta_path = BUNDLE_DIR / "model.json"
    if meta_path.is_file():
        meta = json.loads(meta_path.read_text(encoding="utf-8"))

    by_class = {}
    for row in (
        await session.execute(
            select(Candidate.object_type, func.count(Candidate.id))
            .where(Candidate.reviewed_at.is_not(None))
            .group_by(Candidate.object_type)
        )
    ).all():
        by_class[row[0] or "unlabeled"] = int(row[1])

    by_review = {}
    for row in (
        await session.execute(
            select(Candidate.classification, func.count(Candidate.id)).group_by(
                Candidate.classification
            )
        )
    ).all():
        by_review[row[0]] = int(row[1])

    return {
        "model": {
            "name": meta.get("architecture", "CutoutNet"),
            "domain": meta.get("domain", "synthetic"),
            "sha256": meta.get("sha256"),
            "temperature": meta.get("temperature"),
            "labels": meta.get("labels", []),
            "accuracy": (meta.get("metrics") or {}).get("accuracy"),
            "confusion": meta.get("confusion"),
            "metrics": meta.get("metrics"),
        },
        "human_in_the_loop": {
            "reviewed_by_object_type": by_class,
            "by_classification": by_review,
        },
    }


@router.get("/gradcam/{candidate_id}")
async def candidate_gradcam(
    candidate_id: int,
    session: AsyncSession = Depends(get_session),
):
    """Return spatial Grad-CAM/saliency map for a candidate's 17x17 cutout."""
    cand = await session.get(Candidate, candidate_id)
    if not cand:
        raise HTTPException(404, "Candidate not found")

    frames = (
        await session.scalars(
            select(Frame)
            .where(Frame.dataset_id == cand.dataset_id)
            .order_by(Frame.frame_index)
        )
    ).all()
    frame = next((f for f in frames if f.id == cand.frame_id), None)
    if not frame:
        raise HTTPException(404, "Frame not found")

    # Compute local difference saliency / Grad-CAM from the candidate's actual cutout
    try:
        from astropy.stats import sigma_clipped_stats
        from astrax_engine.io.fits_loader import FITSLoader

        loader = FITSLoader(memmap=False)
        image = loader.load_data(frame.file_path)
        ref_frame = frames[-1] if frame.frame_index < len(frames) / 2 else frames[0]
        ref = loader.load_data(ref_frame.file_path)
        x, y = round(cand.x_centroid), round(cand.y_centroid)
        if (
            image.shape == ref.shape
            and 8 <= x < image.shape[1] - 8
            and 8 <= y < image.shape[0] - 8
        ):
            _, _, std = sigma_clipped_stats(image)
            std = float(std) if np.isfinite(std) and std > 0 else 1.0
            cut = np.s_[y - 8 : y + 9, x - 8 : x + 9]
            sci_cut = (image[cut] - np.median(image[cut])) / std
            ref_cut = (ref[cut] - np.median(ref[cut])) / std
            diff_cut = sci_cut - ref_cut

            # Try PyTorch exact Grad-CAM if torch & model.pt exist; fallback to energy saliency
            pt_path = BUNDLE_DIR / "model.pt"
            heatmap = None
            if pt_path.is_file():
                try:
                    import torch
                    from astrax_engine.detection.inference import features
                    from ml.train import CutoutNet

                    img_in, aux_in = features(sci_cut, ref_cut, cand.motion_speed or 0.0)
                    net = CutoutNet()
                    net.load_state_dict(
                        torch.load(pt_path, weights_only=True, map_location="cpu")
                    )
                    net.eval()
                    img_t = torch.from_numpy(img_in[None])
                    aux_t = torch.from_numpy(aux_in[None])
                    act = net.encoder(img_t)
                    act.retain_grad()
                    emb = net.pool(act).flatten(1)
                    logits = net.head(torch.cat([emb, net.aux_mlp(aux_t)], 1))
                    logits[0, 0].backward()
                    cam = (act.grad.mean((2, 3), keepdim=True) * act).sum(1).relu()[0]
                    cam_np = cam.detach().numpy()
                    cam_np = cam_np / max(float(cam_np.max()), 1e-8)
                    heatmap = np.round(cam_np, 4).tolist()
                except Exception:
                    heatmap = None

            if heatmap is None:
                sal = np.maximum(0.0, diff_cut)
                sal = sal / max(float(sal.max()), 1e-8)
                heatmap = np.round(sal, 4).tolist()

            return {
                "candidate_id": candidate_id,
                "cutout_size": 17,
                "heatmap": heatmap,
                "diff_cutout": np.round(diff_cut, 3).tolist(),
                "method": "CutoutNet Grad-CAM" if len(heatmap) == 8 else "Difference saliency",
            }
    except Exception:
        pass

    # Fallback to bundled reference Grad-CAM array if FITS file isn't readable
    ref_cam = BUNDLE_DIR / "gradcam.npy"
    if ref_cam.is_file():
        arr = np.load(ref_cam)[0]
        arr = arr / max(float(arr.max()), 1e-8)
        return {
            "candidate_id": candidate_id,
            "cutout_size": int(arr.shape[0]),
            "heatmap": np.round(arr, 4).tolist(),
            "method": "Reference Grad-CAM",
        }
    raise HTTPException(404, "Grad-CAM unavailable")
