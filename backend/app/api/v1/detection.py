"""
AstraX AI — Detection API Router
Handles source detection and motion analysis pipeline.
"""

import logging
import time
from datetime import datetime
from pathlib import Path

import numpy as np
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.db.models import Candidate, Dataset, Frame, ProcessingTask, get_session
from app.models.schemas import DetectionRequest, TaskStatusResponse
from app.services.file_types import (
    DATA_EXTS,
    FITS_EXTS,
    IMAGE_EXTS,
    normalized_extension,
)
from app.services.task_scheduler import schedule_coroutine
from app.services.telemetry import (
    CANDIDATES_DETECTED,
    DETECTION_DURATION_SECONDS,
    DETECTION_RUNS,
    trace_span,
)

logger = logging.getLogger("astrax.detection")
router = APIRouter()


class SegmentationRequest(BaseModel):
    """Run lightweight Astro R-CNN-style instance segmentation on one frame."""

    dataset_id: int
    frame_index: int = 0
    threshold_sigma: float = Field(default=3.0, ge=0.5, le=25.0)
    min_area: int = Field(default=5, ge=1, le=10_000)
    max_sources: int = Field(default=500, ge=1, le=5_000)
    include_deblending: bool = True


def _load_frame_image(frame: Frame) -> np.ndarray:
    """Load a FITS or standard image frame as a 2D float64 array."""
    frame_path = Path(frame.file_path)
    if not frame_path.exists():
        raise HTTPException(status_code=404, detail=f"File not found: {frame.filename}")

    frame_ext = normalized_extension(frame_path)
    if frame_ext in FITS_EXTS:
        from astrax_engine.io.fits_loader import FITSLoader

        return FITSLoader().load_data(frame_path)

    if frame_ext in IMAGE_EXTS:
        import cv2

        image = cv2.imread(str(frame_path), cv2.IMREAD_GRAYSCALE)
        if image is None:
            raise HTTPException(
                status_code=400, detail=f"Could not read image: {frame.filename}"
            )
        return image.astype(np.float64)

    raise HTTPException(
        status_code=400,
        detail="Segmentation requires a FITS, JPG, JPEG, or PNG frame",
    )


@router.post("/segmentation")
async def run_instance_segmentation(
    body: SegmentationRequest,
    session: AsyncSession = Depends(get_session),
):
    """Detect, classify, and optionally deblend sources in a single frame."""
    dataset = await session.get(Dataset, body.dataset_id)
    if not dataset:
        raise HTTPException(status_code=404, detail="Dataset not found")

    result = await session.execute(
        select(Frame).where(
            Frame.dataset_id == body.dataset_id,
            Frame.frame_index == body.frame_index,
        )
    )
    frame = result.scalar_one_or_none()
    if not frame:
        raise HTTPException(
            status_code=404, detail=f"Frame {body.frame_index} not found"
        )

    try:
        from astrax_engine.detection.segmentation import run_segmentation
        from astrax_engine.detection.deblending import run_deblending

        image_data = _load_frame_image(frame)
        segmentation = run_segmentation(
            image_data,
            threshold_sigma=body.threshold_sigma,
            min_area=body.min_area,
            max_sources=body.max_sources,
            multi_threshold=True,
        )

        deblend = None
        if body.include_deblending:
            deblend = run_deblending(
                image_data,
                label_map=segmentation.label_map,
                min_area=body.min_area,
            )

        sources = [
            {
                "source_id": src.source_id,
                "class_id": src.class_id,
                "class_name": src.class_name,
                "score": src.score,
                "bbox": list(src.bbox),
                "x_centroid": src.x_centroid,
                "y_centroid": src.y_centroid,
                "area_pixels": src.area_pixels,
                "flux": src.flux,
                "peak_value": src.peak_value,
                "ellipticity": src.ellipticity,
                "fwhm": src.fwhm,
                "concentration_index": src.concentration_index,
            }
            for src in segmentation.sources
        ]

        return {
            "dataset_id": body.dataset_id,
            "frame_index": body.frame_index,
            "frame_filename": frame.filename,
            "image_shape": list(segmentation.image_shape),
            "n_sources": len(sources),
            "n_stars": segmentation.n_stars,
            "n_galaxies": segmentation.n_galaxies,
            "sources": sources,
            "deblending": {
                "n_blended_groups": deblend.n_blended_groups,
                "n_total_components": deblend.n_total_components,
                "components": [
                    {
                        "component_id": comp.component_id,
                        "parent_label": comp.parent_label,
                        "x_centroid": comp.x_centroid,
                        "y_centroid": comp.y_centroid,
                        "flux": comp.flux,
                        "peak_value": comp.peak_value,
                        "area_pixels": comp.area_pixels,
                        "confidence": comp.confidence,
                    }
                    for comp in deblend.components[: body.max_sources]
                ],
            }
            if deblend
            else None,
        }
    except HTTPException:
        raise
    except Exception as exc:
        logger.error("Segmentation failed: %s", exc, exc_info=True)
        raise HTTPException(status_code=500, detail=str(exc))


@router.post("/run", response_model=TaskStatusResponse, status_code=202)
async def run_detection(
    body: DetectionRequest,
    background_tasks: BackgroundTasks,
    session: AsyncSession = Depends(get_session),
):
    """Launch the detection pipeline on a dataset."""
    dataset = await session.get(Dataset, body.dataset_id)
    if not dataset:
        raise HTTPException(status_code=404, detail="Dataset not found")
    if dataset.status in {"empty", "error"}:
        raise HTTPException(
            status_code=400,
            detail=f"Dataset cannot be processed (status: {dataset.status})",
        )

    task = ProcessingTask(
        task_type="detection",
        dataset_id=body.dataset_id,
        status="pending",
        message="Detection pipeline queued",
    )
    session.add(task)
    await session.commit()

    args = (
        task.id,
        body.dataset_id,
        body.fwhm,
        body.threshold_sigma,
        body.motion_threshold,
        body.min_persistence,
        body.enable_motion_detection,
        body.enable_false_positive_filter,
    )

    if settings.broker_url:
        from app.worker import detect
        import asyncio

        try:
            await asyncio.to_thread(detect.apply_async, args=args, retry=False)
        except Exception as exc:
            task.status = "failed"
            task.error_message = "Queue unavailable"
            await session.commit()
            raise HTTPException(503, "Queue unavailable") from exc
    else:
        schedule_coroutine(background_tasks, _run_detection_pipeline, *args)
    return task


async def _run_detection_pipeline(
    task_id: int,
    dataset_id: int,
    fwhm: float,
    threshold_sigma: float,
    motion_threshold: float,
    min_persistence: int,
    enable_motion: bool,
    enable_filter: bool,
):
    """Background: Run the full detection pipeline."""
    from app.db.models import async_session

    try:
        import asyncio

        async with async_session() as session:
            task = await session.get(ProcessingTask, task_id)
            if not task:
                logger.error(f"Detection task {task_id} disappeared before execution")
                return
            if task.status == "completed":
                return
            task.status = "running"
            task.started_at = datetime.utcnow()
            task.message = "Waiting for dataset indexing to complete..."
            await session.commit()

            # Wait for the background dataset indexing to complete
            max_wait_seconds = 300  # 5 minutes max wait for large files
            for _ in range(max_wait_seconds):
                dataset = await session.get(Dataset, dataset_id)
                if dataset.status == "ready":
                    break
                elif dataset.status in {"empty","error"}:
                    task.status = "failed"
                    task.error_message = "Dataset empty or indexing failed"
                    await session.commit()
                    return
                await asyncio.sleep(1.0)
                await session.refresh(dataset)

            # Check if we timed out
            await session.refresh(dataset)
            if dataset.status != "ready":
                task.status = "failed"
                task.error_message = (
                    f"Dataset indexing timed out (status: {dataset.status})"
                )
                await session.commit()
                return

            task.message = "Loading frames..."
            task.progress = 0.05
            await session.commit()

            # Get frames
            result = await session.execute(
                select(Frame)
                .where(Frame.dataset_id == dataset_id)
                .order_by(Frame.frame_index)
            )
            frames = result.scalars().all()

            if not frames:
                task.status = "failed"
                task.error_message = "No frames found in dataset. Ensure the dataset finished indexing correctly."
                await session.commit()
                return

            from app.services.provenance import fingerprint

            pipeline_start = time.perf_counter()
            stages: list[dict] = []
            t_load_start = time.perf_counter()
            dataset_digest = await asyncio.to_thread(fingerprint, frames)
            total_frames = len(frames)
            all_candidates = []
            raw_detections_count = 0
            filtered_detections_count = 0
            detect_duration_ms = 0.0
            filter_duration_ms = 0.0
            stages.append(
                {
                    "stage": "frame_loading_and_fingerprint",
                    "status": "completed",
                    "duration_ms": round((time.perf_counter() - t_load_start) * 1000.0, 2),
                    "input_count": total_frames,
                    "output_count": total_frames,
                }
            )

            frame_types = {
                "fits": 0,
                "image": 0,
                "data": 0,
                "unknown": 0,
            }
            models_used = set()
            for frame in frames:
                frame_ext = normalized_extension(frame.file_path)
                if frame_ext in FITS_EXTS:
                    frame_types["fits"] += 1
                elif frame_ext in IMAGE_EXTS:
                    frame_types["image"] += 1
                elif frame_ext in DATA_EXTS:
                    frame_types["data"] += 1
                else:
                    frame_types["unknown"] += 1

            try:
                from astrax_engine.detection.vision import detect_vision_sources

                if frame_types["data"]:
                    from astrax_engine.detection.data import detect_data_anomalies

                has_engine = True
            except ImportError as ie:
                raise RuntimeError("Detection engine unavailable") from ie

            task.message = f"Running detection on {total_frames} frame(s)..."
            task.progress = 0.1
            await session.commit()

            for i, frame in enumerate(frames):
                progress = 0.1 + (i + 1) / total_frames * 0.7  # 10% to 80%
                task.progress = progress
                task.message = (
                    f"Processing {frame.filename} ({i + 1}/{total_frames})..."
                )
                await session.commit()

                frame_ext = normalized_extension(frame.file_path)
                is_fits = frame_ext in FITS_EXTS
                is_image = frame_ext in IMAGE_EXTS
                is_data = frame_ext in DATA_EXTS

                if has_engine:
                    sources = []

                    if is_fits:
                        # Astro Pipeline
                        try:
                            from astrax_engine.analysis.evidence import measure

                            t_det = time.perf_counter()
                            image_data, sources = await asyncio.to_thread(
                                measure, frame, fwhm, threshold_sigma
                            )
                            detect_duration_ms += (time.perf_counter() - t_det) * 1000.0
                            raw_detections_count += len(sources)
                            models_used.add("DAOStarFinder")
                            if enable_filter and sources:
                                try:
                                    from astrax_engine.detection.filtering import (
                                        filter_false_positives,
                                        remove_duplicates,
                                    )
                                    from astrax_engine.detection.ranking import (
                                        rank_candidates,
                                    )

                                    t_flt = time.perf_counter()
                                    sources = remove_duplicates(
                                        sources, distance_threshold=max(2.0, fwhm)
                                    )
                                    sources = filter_false_positives(
                                        sources,
                                        image_data,
                                        snr_threshold=max(3.0, threshold_sigma * 0.6),
                                    )
                                    sources = [
                                        src
                                        for src in sources
                                        if not src.get("rejected")
                                    ]
                                    for src in sources:
                                        src["total_frames"] = total_frames
                                    sources = rank_candidates(sources)
                                    filter_duration_ms += (time.perf_counter() - t_flt) * 1000.0
                                    models_used.update(
                                        {"FalsePositiveFilter", "CandidateRanker"}
                                    )
                                except Exception as e:
                                    raise RuntimeError("FITS filtering failed") from e
                            filtered_detections_count += len(sources)
                            task.message = f"DAOStarFinder detected {len(sources)} sources in {frame.filename}"
                            await session.commit()
                        except Exception as e:
                            raise RuntimeError(
                                f"Detection failed for {frame.filename}"
                            ) from e

                    elif is_image:
                        # Vision Pipeline
                        try:
                            sources = detect_vision_sources(frame.file_path)
                            models_used.add("OpenCV_Vision")
                            task.message = f"Vision pipeline detected {len(sources)} objects in {frame.filename}"
                            await session.commit()
                        except Exception as e:
                            raise RuntimeError(
                                f"Detection failed for {frame.filename}"
                            ) from e

                    elif is_data:
                        # Multi-Model Ensemble Pipeline
                        try:
                            task.message = f"Running 5-model ensemble on {frame.filename} (IsolationForest, LOF, EllipticEnvelope, SGDOneClassSVM, ZScore)..."
                            await session.commit()

                            sources = detect_data_anomalies(frame.file_path)
                            models_used.update(
                                [
                                    "IsolationForest",
                                    "LocalOutlierFactor",
                                    "EllipticEnvelope",
                                    "SGDOneClassSVM",
                                    "ZScoreOutlier",
                                ]
                            )

                            task.message = f"Ensemble detected {len(sources)} anomalies in {frame.filename}"
                            await session.commit()
                        except Exception as e:
                            raise RuntimeError(
                                f"Detection failed for {frame.filename}"
                            ) from e

                    # Map sources to candidates and save to DB
                    for src in sources:
                        # Compute a basic confidence score if not already provided
                        raw_confidence = src.get("confidence_score", 0.0)
                        if raw_confidence == 0.0:
                            # Derive from SNR using sigmoid
                            snr = src.get("snr", 0.0)
                            raw_confidence = 1.0 / (1.0 + np.exp(-0.3 * (snr - 10)))

                        # Verification
                        notes_str = src.get("notes", "") or ""
                        meta_json = {
                            "frame_type": "fits"
                            if is_fits
                            else "image"
                            if is_image
                            else "data"
                            if is_data
                            else "unknown",
                        }
                        for meta_key in (
                            "score_breakdown",
                            "review_priority",
                            "rejection_reason",
                            "wcs_warning",
                        ):
                            if meta_key in src:
                                meta_json[meta_key] = src.get(meta_key)
                        object_type = None

                        candidate = Candidate(
                            frame_id=frame.id,
                            dataset_id=dataset_id,
                            x_centroid=src.get("x", 0.0),
                            y_centroid=src.get("y", 0.0),
                            ra=src.get("ra"),
                            dec=src.get("dec"),
                            flux=src.get("flux"),
                            magnitude=src.get("mag"),
                            snr=src.get("snr"),
                            fwhm=src.get("fwhm"),
                            sharpness=src.get("sharpness"),
                            roundness=src.get("roundness"),
                            confidence_score=round(float(raw_confidence), 4),
                            risk_score=round(
                                float(
                                    src.get(
                                        "risk_score", max(0.0, 1.0 - raw_confidence)
                                    )
                                ),
                                4,
                            ),
                            persistence_score=round(
                                float(src.get("persistence_score", 0.0)), 4
                            ),
                            detection_count=int(src.get("detection_count", 1)),
                            notes=notes_str,
                            object_type=object_type,
                            metadata_json=meta_json,
                            detection_method=src.get("detection_method", "algorithmic"),
                        )
                        all_candidates.append(candidate)

            from astrax_engine import __version__
            from astrax_engine.analysis.sequence import select_tracks

            import os

            if frame_types["fits"] > 0:
                stages.append(
                    {
                        "stage": "source_detection",
                        "status": "completed",
                        "duration_ms": round(detect_duration_ms, 2),
                        "input_count": frame_types["fits"],
                        "output_count": raw_detections_count,
                    }
                )
                stages.append(
                    {
                        "stage": "false_positive_filtering",
                        "status": "completed" if enable_filter else "skipped",
                        "duration_ms": round(filter_duration_ms, 2),
                        "input_count": raw_detections_count,
                        "output_count": filtered_detections_count,
                    }
                )

            fits_frames = [
                f for f in frames if normalized_extension(f.file_path) in FITS_EXTS
            ]
            model_hash = None
            if enable_motion and len(fits_frames) >= 2:
                task.message = "Linking registered FITS detections"
                task.progress = 0.85
                await session.commit()
                pre_track_count = len(all_candidates)
                t_trk = time.perf_counter()
                with trace_span("astrax.tracking", {"dataset_id": dataset_id, "task_id": task_id}):
                    all_candidates = await asyncio.to_thread(
                        select_tracks,
                        fits_frames,
                        all_candidates,
                        min_persistence,
                        motion_threshold,
                    )
                models_used.add("Kalman / Hungarian")
                stages.append(
                    {
                        "stage": "motion_tracking",
                        "status": "completed",
                        "duration_ms": round((time.perf_counter() - t_trk) * 1000.0, 2),
                        "input_count": pre_track_count,
                        "output_count": len(all_candidates),
                    }
                )
                if len(fits_frames) >= 3 and all_candidates:
                    from astrax_engine.analysis.evidence import classify

                    t_ml = time.perf_counter()
                    bundle = (
                        Path(__file__).resolve().parents[3] / "models" / "synthetic-v1"
                    )
                    with trace_span("astrax.ml_classify", {"candidates": len(all_candidates)}):
                        model_hash = await asyncio.to_thread(
                            classify, fits_frames, all_candidates, bundle
                        )
                    models_used.add("CutoutNet synthetic-v1 (experimental)")
                    stages.append(
                        {
                            "stage": "ml_cutout_classification",
                            "status": "completed",
                            "duration_ms": round((time.perf_counter() - t_ml) * 1000.0, 2),
                            "input_count": len(all_candidates),
                            "output_count": len(all_candidates),
                        }
                    )
            else:
                stages.append(
                    {
                        "stage": "motion_tracking",
                        "status": "skipped",
                        "duration_ms": 0.0,
                        "input_count": len(all_candidates),
                        "output_count": len(all_candidates),
                    }
                )

            manifest = dict(
                run_id=task_id,
                model_sha256=model_hash,
                dataset_id=dataset_id,
                dataset_sha256=dataset_digest,
                engine_version=__version__,
                git_commit=os.getenv("GIT_COMMIT"),
                parameters=dict(
                    fwhm=fwhm,
                    threshold_sigma=threshold_sigma,
                    motion_threshold=motion_threshold,
                    min_persistence=min_persistence,
                    enable_motion_detection=enable_motion,
                    enable_false_positive_filter=enable_filter,
                ),
            )
            for c in all_candidates:
                meta = dict(c.metadata_json or {})
                snr_comp = min(1.0, max(0.0, float(c.snr or 0.0) / 25.0))
                persist_comp = min(1.0, max(0.0, float(c.persistence_score or 0.0)))
                rms_px = meta.get("linear_rms_px")
                motion_comp = (
                    max(0.0, min(1.0, 1.0 - float(rms_px) / 5.0))
                    if rms_px is not None
                    else 0.5
                )
                ml_scores = meta.get("synthetic_model_scores") or {}
                ml_moving = float(ml_scores.get("moving", 0.0)) if ml_scores else None
                breakdown = meta.get("score_breakdown") or {}
                breakdown.update(
                    {
                        "snr_score": round(snr_comp, 4),
                        "frame_persistence": round(persist_comp, 4),
                        "motion_consistency": round(motion_comp, 4),
                        "artifact_rejection": 1.0 if enable_filter else 0.5,
                        "ml_moving_score": round(ml_moving, 4) if ml_moving is not None else None,
                    }
                )
                c.metadata_json = {**meta, "run_id": task_id, "score_breakdown": breakdown}
            if await asyncio.to_thread(fingerprint, frames) != dataset_digest:
                raise ValueError("Dataset changed during detection")
            session.add_all(all_candidates)
            total_elapsed = time.perf_counter() - pipeline_start
            stages.append(
                {
                    "stage": "provenance_and_persistence",
                    "status": "completed",
                    "duration_ms": round(total_elapsed * 1000.0, 2),
                    "input_count": len(all_candidates),
                    "output_count": len(all_candidates),
                }
            )
            DETECTION_RUNS.labels("completed").inc()
            DETECTION_DURATION_SECONDS.observe(total_elapsed)
            if all_candidates:
                CANDIDATES_DETECTED.inc(len(all_candidates))
            # Complete
            task.status = "completed"
            task.progress = 1.0
            task.completed_at = datetime.utcnow()
            task.message = f"Detection complete: {len(all_candidates)} candidates found"
            task.result_json = {
                "total_candidates": len(all_candidates),
                "manifest": manifest,
                "stages": stages,
                "duration_ms": round(total_elapsed * 1000.0, 2),
                "frames_processed": total_frames,
                "dataset_type": "mixed"
                if sum(1 for count in frame_types.values() if count) > 1
                else next(
                    (kind for kind, count in frame_types.items() if count), "unknown"
                ),
                "frame_types": frame_types,
                "models_used": sorted(models_used) if models_used else ["none"],
                "quality_note": "Confidence scores are heuristic rankings, not a guaranteed scientific accuracy rate.",
            }
            await session.commit()

            logger.info(
                f"Detection task {task_id} completed: {len(all_candidates)} candidates for dataset {dataset_id}"
            )

    except Exception as e:
        DETECTION_RUNS.labels("failed").inc()
        logger.error(f"Detection failed for task {task_id}: {e}", exc_info=True)
        try:
            async with async_session() as session:
                task = await session.get(ProcessingTask, task_id)
                if task:
                    task.status = "failed"
                    task.error_message = str(e)
                    await session.commit()
        except Exception:
            pass


@router.post("/demo", response_model=TaskStatusResponse, status_code=202)
async def demo(
    background_tasks: BackgroundTasks, session: AsyncSession = Depends(get_session)
):
    import asyncio, uuid
    from app.services.sample import sample_frames
    from .datasets import _index_dataset

    folder = settings.upload_dir / str(uuid.uuid4())
    await asyncio.to_thread(sample_frames, folder)
    dataset = Dataset(
        name="Simulated moving source", source_path=str(folder), status="pending"
    )
    session.add(dataset)
    await session.commit()
    await _index_dataset(dataset.id, str(folder))
    await session.refresh(dataset)
    return await run_detection(
        DetectionRequest(
            dataset_id=dataset.id, min_persistence=4, enable_false_positive_filter=False
        ),
        background_tasks,
        session,
    )


@router.post("/{task_id}/replay", response_model=TaskStatusResponse, status_code=202)
async def replay(
    task_id: int,
    background_tasks: BackgroundTasks,
    session: AsyncSession = Depends(get_session),
):
    import asyncio
    from app.services.provenance import fingerprint

    previous = await session.get(ProcessingTask, task_id)
    manifest = (previous.result_json or {}).get("manifest") if previous else None
    if not manifest:
        raise HTTPException(404, "No replay manifest")
    frames = (
        await session.scalars(
            select(Frame)
            .where(Frame.dataset_id == previous.dataset_id)
            .order_by(Frame.frame_index)
        )
    ).all()
    if await asyncio.to_thread(fingerprint, frames) != manifest["dataset_sha256"]:
        raise HTTPException(409, "Dataset changed")
    request = DetectionRequest(dataset_id=previous.dataset_id, **manifest["parameters"])
    return await run_detection(request, background_tasks, session)
