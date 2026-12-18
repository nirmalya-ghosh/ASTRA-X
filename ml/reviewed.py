"""Build sequence-disjoint training arrays from local reviewed FITS detections."""

import asyncio, json, hashlib, sys
from pathlib import Path
import numpy as np
from astrax_engine.detection.inference import LABELS


def verify_groups(manifest):
    groups = {}
    datasets = set()
    for row in manifest:
        split = row["split"]
        if split not in ("train", "validation", "test") or not row["field"]:
            raise ValueError("Missing split or sky field")
        if row["dataset_id"] in datasets:
            raise ValueError("Duplicate sequence")
        datasets.add(row["dataset_id"])
        if groups.setdefault(row["field"], split) != split:
            raise ValueError("Field overlaps splits")
    if set(groups.values()) != {"train", "validation", "test"}:
        raise ValueError("Three independent partitions required")


async def build(manifest, out):
    from app.db.models import async_session, Frame, Candidate, ProcessingTask
    from app.services.provenance import fingerprint
    from app.services.file_types import normalized_extension, FITS_EXTS
    from astrax_engine.analysis.evidence import cutout_batches
    from sqlalchemy import select

    verify_groups(manifest)
    records = []
    seen = set()
    async with async_session() as db:
        for row in manifest:
            job = await db.get(ProcessingTask, row["run_id"])
            if (
                not job
                or job.dataset_id != row["dataset_id"]
                or job.status != "completed"
                or job.task_type != "detection"
            ):
                raise ValueError("Invalid run")
            frames = (
                await db.scalars(
                    select(Frame)
                    .where(Frame.dataset_id == job.dataset_id)
                    .order_by(Frame.frame_index)
                )
            ).all()
            if len(frames) < 3 or any(
                normalized_extension(f.file_path) not in FITS_EXTS
                or (f.header_json or {}).get("SYNTH")
                for f in frames
            ):
                raise ValueError(
                    "Expected a non-demo FITS sequence of at least three frames"
                )
            if fingerprint(frames) != job.result_json["manifest"]["dataset_sha256"]:
                raise ValueError("Input changed")
            for frame in frames:
                with open(frame.file_path, "rb") as f:
                    key = hashlib.file_digest(f, "sha256").digest()
                if key in seen:
                    raise ValueError("Repeated exposure")
                seen.add(key)
            candidates = (
                await db.scalars(
                    select(Candidate)
                    .where(
                        Candidate.dataset_id == job.dataset_id,
                        Candidate.metadata_json["run_id"].as_integer() == job.id,
                        Candidate.classification.in_(["confirmed", "rejected"]),
                        Candidate.reviewed_at.is_not(None),
                    )
                    .order_by(Candidate.id)
                )
            ).all()
            if any(
                c.object_type not in LABELS
                or (c.classification == "rejected" and c.object_type == "moving")
                for c in candidates
            ):
                raise ValueError("Explicit consistent class labels required")
            count = len(records)
            for selected, crops in cutout_batches(frames, candidates):
                for c, (image, aux) in zip(selected, crops):
                    records.append(
                        (image, aux, LABELS.index(c.object_type), row["split"], c.id)
                    )
            if len(records) == count:
                raise ValueError("No eligible reviews in sequence")
    x, a, y, split, ids = map(np.stack, zip(*records))
    out.parent.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(
        out, x=x, a=a, y=y, split=split, ids=ids, manifest=json.dumps(manifest)
    )


def partitions(path):
    with np.load(path, allow_pickle=False) as data:
        verify_groups(json.loads(str(data["manifest"])))
        result = []
        for split in ("train", "validation", "test"):
            mask = data["split"] == split
            x, a, y = [data[k][mask] for k in ("x", "a", "y")]
            if set(y) != set(range(len(LABELS))):
                raise ValueError(f"Missing class in {split}")
            result.append((x, a, y))
        return result


if __name__ == "__main__":
    asyncio.run(build(json.loads(Path(sys.argv[1]).read_text()), Path(sys.argv[2])))
