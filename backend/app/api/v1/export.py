"""Create, verify and serve observation files for a completed export task."""

import asyncio
import csv
import json
import logging
from datetime import datetime
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from fastapi.responses import FileResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.db.models import Candidate, Dataset, Frame, ProcessingTask, get_session
from app.models.schemas import (
    CandidateResponse,
    ExportRequest,
    ExportResponse,
    TaskStatusResponse,
)

router = APIRouter()
formats = {"json", "csv", "pdf", "fits", "ades_psv", "ades_xml"}
columns = "id frame_id dataset_id x_centroid y_centroid ra dec flux snr magnitude motion_speed detection_count confidence_score classification object_type".split()


def _extension_for(fmt: str) -> str:
    if fmt == "ades_psv":
        return "psv"
    if fmt == "ades_xml":
        return "xml"
    return fmt


def generate(path, fmt, rows, options=None):
    options = options or {}
    if fmt == "json":
        path.write_text(json.dumps(rows, allow_nan=False, indent=2), encoding="utf8")
    elif fmt == "csv":
        with path.open("w", newline="", encoding="utf8") as f:
            writer = csv.writer(f)
            writer.writerow(columns)
            for row in rows:
                values = [row[k] for k in columns]
                writer.writerow(
                    [
                        "'" + v
                        if isinstance(v, str)
                        and v.lstrip().startswith(("=", "+", "-", "@"))
                        else v
                        for v in values
                    ]
                )
    elif fmt == "fits":
        from astropy.io import fits
        from astropy.table import Table

        data = {
            k: [
                r[k]
                if r[k] is not None
                else ("" if k in ("object_type", "classification") else float("nan"))
                for r in rows
            ]
            for k in columns
        }
        table = Table(data)
        for k in ("ra", "dec"):
            table[k].unit = "deg"
        for k in ("x_centroid", "y_centroid"):
            table[k].unit = "pix"
        table.write(path, format="fits", overwrite=True)
        with fits.open(path) as f:
            f.verify("exception")
            if len(f[1].data) != len(rows):
                raise ValueError("FITS row count mismatch")
    elif fmt == "pdf":
        from reportlab.pdfgen.canvas import Canvas

        pdf = Canvas(str(path), pagesize=(612, 792))
        for offset in range(0, len(rows), 44):
            pdf.setFont("Helvetica-Bold", 14)
            pdf.drawString(
                30,
                752,
                "ASTRA-X / Dataset %s / Observation log" % (rows[0]["dataset_id"]),
            )
            pdf.setFont("Courier", 9)
            pdf.drawString(
                30,
                728,
                "ID       Frame   RA (deg)       Dec (deg)      SNR       Score    Review",
            )
            for i, r in enumerate(rows[offset : offset + 44]):

                def num(k):
                    return "-" if r[k] is None else f"{r[k]:.6g}"

                pdf.drawString(
                    30,
                    707 - i * 15,
                    f"{r['id']:<9}{r['frame_id']:<8}{num('ra'):<15}{num('dec'):<15}{num('snr'):<10}{r['confidence_score']:<9.3f}{r['classification']}",
                )
            pdf.drawString(
                30,
                26,
                "Heuristic scores. Reviewer labels do not establish object identity.",
            )
            pdf.showPage()
        pdf.save()
    elif fmt == "ades_psv":
        from astrax_engine.io.exporters import export_ades_psv

        content = export_ades_psv(
            rows,
            observatory_code=options.get("observatory_code", "500"),
            observer=options.get("observer", "AstraX Observer"),
            measurer=options.get("measurer", "AstraX Engine"),
            ast_cat=options.get("ast_cat", "Gaia3"),
        )
        path.write_text(content, encoding="utf8")
    elif fmt == "ades_xml":
        from astrax_engine.io.exporters import export_ades_xml

        content = export_ades_xml(
            rows,
            observatory_code=options.get("observatory_code", "500"),
            observer=options.get("observer", "AstraX Observer"),
            measurer=options.get("measurer", "AstraX Engine"),
            ast_cat=options.get("ast_cat", "Gaia3"),
        )
        path.write_text(content, encoding="utf8")
    else:
        raise ValueError("Invalid format")


@router.post("", response_model=ExportResponse, status_code=202)
async def create_export(
    body: ExportRequest,
    background_tasks: BackgroundTasks,
    session: AsyncSession = Depends(get_session),
):
    if body.format not in formats or body.include_images:
        raise HTTPException(422, "Select CSV, JSON, PDF, FITS, ADES_PSV, or ADES_XML without images")
    if not await session.get(Dataset, body.dataset_id):
        raise HTTPException(404, "Dataset not found")
    task = ProcessingTask(
        task_type="export",
        dataset_id=body.dataset_id,
        status="pending",
        message="Preparing export",
    )
    session.add(task)
    await session.commit()
    background_tasks.add_task(_run_export, task.id, body)
    return ExportResponse(task_id=task.id, format=body.format, status="pending")


async def _run_export(task_id, request):
    from app.db.models import async_session

    async with async_session() as db:
        task = await db.get(ProcessingTask, task_id)
        task.status = "running"
        task.started_at = datetime.utcnow()
        await db.commit()
        try:
            q = (
                select(Candidate, Frame)
                .join(Frame, Candidate.frame_id == Frame.id)
                .where(Candidate.dataset_id == request.dataset_id)
            )
            if request.candidate_ids is not None:
                q = q.where(Candidate.id.in_(request.candidate_ids))
            rows = []
            for c, f in (await db.execute(q.order_by(Candidate.id))).all():
                d = CandidateResponse.model_validate(c).model_dump(
                    mode="json",
                    exclude=set() if request.include_metadata else {"metadata_json"},
                )
                d["obs_time"] = f.date_obs
                d["filter_name"] = f.filter_name
                rows.append(d)
            if not rows:
                raise ValueError("No matching observations")
            ext = _extension_for(request.format)
            path = settings.export_dir / f"{task_id}.{ext}"
            options = {
                "observatory_code": getattr(request, "observatory_code", "500"),
                "observer": getattr(request, "observer", "AstraX Observer"),
                "measurer": getattr(request, "measurer", "AstraX Engine"),
                "ast_cat": getattr(request, "ast_cat", "Gaia3"),
            }
            await asyncio.to_thread(generate, path, request.format, rows, options)
            task.status = "completed"
            task.progress = 1
            task.message = "Export ready"
            task.result_json = dict(format=request.format, ext=ext, rows=len(rows))
        except Exception as exc:
            logging.exception("Export failed")
            task.status = "failed"
            task.error_message = str(exc) or "Unable to export. Check selection and file format."
        task.completed_at = datetime.utcnow()
        await db.commit()


@router.get("/{task_id}/status", response_model=TaskStatusResponse)
async def get_export_status(task_id: int, session: AsyncSession = Depends(get_session)):
    task = await session.get(ProcessingTask, task_id)
    if not task or task.task_type != "export":
        raise HTTPException(404, "Export not found")
    return task


@router.get("/{task_id}/download")
async def download(task_id: int, session: AsyncSession = Depends(get_session)):
    task = await get_export_status(task_id, session)
    meta = task.result_json or {}
    fmt = meta.get("format")
    ext = meta.get("ext") or _extension_for(str(fmt or ""))
    if task.status != "completed" or fmt not in formats:
        raise HTTPException(409, "Export unavailable")
    path = settings.export_dir / f"{task_id}.{ext}"
    if not path.is_file():
        raise HTTPException(404, "File missing")
    return FileResponse(path, filename="astrax-" + path.name)
