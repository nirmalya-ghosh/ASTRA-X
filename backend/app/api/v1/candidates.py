"""
AstraX AI — Candidates API Router
"""

import logging
from datetime import datetime
from typing import Optional
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select, func
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import get_session, Candidate
from app.models.schemas import CandidateResponse, CandidateListResponse, CandidateReview

logger = logging.getLogger("astrax.candidates")
router = APIRouter()


@router.get("", response_model=CandidateListResponse)
async def list_candidates(
    dataset_id: Optional[int] = None,
    classification: Optional[str] = None,
    run_id: Optional[int] = None,
    min_confidence: Optional[float] = None,
    sort_by: str = Query(
        "confidence_score", pattern="^(confidence_score|created_at|snr|magnitude)$"
    ),
    sort_order: str = Query("desc", pattern="^(asc|desc)$"),
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=200),
    session: AsyncSession = Depends(get_session),
):
    """List candidates with filtering, sorting, and pagination."""
    query = select(Candidate)
    count_query = select(func.count(Candidate.id))

    if run_id is not None:
        criterion = Candidate.metadata_json["run_id"].as_integer() == run_id
        query = query.where(criterion)
        count_query = count_query.where(criterion)
    if dataset_id:
        query = query.where(Candidate.dataset_id == dataset_id)
        count_query = count_query.where(Candidate.dataset_id == dataset_id)
    if classification:
        query = query.where(Candidate.classification == classification)
        count_query = count_query.where(Candidate.classification == classification)
    if min_confidence is not None:
        query = query.where(Candidate.confidence_score >= min_confidence)
        count_query = count_query.where(Candidate.confidence_score >= min_confidence)

    # Sorting
    sort_col = getattr(Candidate, sort_by)
    query = query.order_by(
        sort_col.desc() if sort_order == "desc" else sort_col.asc(), Candidate.id
    )

    total = (await session.execute(count_query)).scalar() or 0
    offset = (page - 1) * page_size
    result = await session.execute(query.offset(offset).limit(page_size))

    return CandidateListResponse(
        candidates=result.scalars().all(),
        total=total,
        page=page,
        page_size=page_size,
    )


@router.get("/{candidate_id}", response_model=CandidateResponse)
async def get_candidate(
    candidate_id: int,
    session: AsyncSession = Depends(get_session),
):
    """Get detailed candidate information."""
    candidate = await session.get(Candidate, candidate_id)
    if not candidate:
        raise HTTPException(status_code=404, detail="Candidate not found")
    return candidate


@router.patch("/{candidate_id}", response_model=CandidateResponse)
async def review_candidate(
    candidate_id: int,
    body: CandidateReview,
    session: AsyncSession = Depends(get_session),
):
    """Review/classify a candidate."""
    candidate = await session.get(Candidate, candidate_id)
    if not candidate:
        raise HTTPException(status_code=404, detail="Candidate not found")

    candidate.classification = body.classification
    if body.object_type is not None:
        candidate.object_type = body.object_type
    if body.notes is not None:
        candidate.notes = body.notes
    candidate.reviewed_at = datetime.utcnow()

    return candidate


@router.post("/bulk-review")
async def bulk_review(
    candidate_ids: list[int],
    classification: str,
    session: AsyncSession = Depends(get_session),
):
    """Bulk review multiple candidates."""
    updated = 0
    for cid in candidate_ids:
        candidate = await session.get(Candidate, cid)
        if candidate:
            candidate.classification = classification
            candidate.reviewed_at = datetime.utcnow()
            updated += 1

    return {"updated": updated}


@router.post("/{candidate_id}/classify-ai", response_model=CandidateResponse)
async def ai_classify_candidate(
    candidate_id: int,
    session: AsyncSession = Depends(get_session),
):
    """Use AI to analyze and classify a candidate based on its metrics."""
    from app.config import settings
    from openai import AsyncOpenAI

    candidate = await session.get(Candidate, candidate_id)
    if not candidate:
        raise HTTPException(status_code=404, detail="Candidate not found")

    # Find an available LLM provider
    api_key = None
    base_url = None
    model = None

    if settings.llm_deepseek_api_key:
        api_key = settings.llm_deepseek_api_key
        base_url = "https://api.deepseek.com"
        model = "deepseek-chat"
    elif settings.llm_openai_api_key:
        api_key = settings.llm_openai_api_key
        base_url = "https://api.openai.com/v1"
        model = "gpt-4o-mini"
    elif settings.llm_openrouter_api_key:
        api_key = settings.llm_openrouter_api_key
        base_url = "https://openrouter.ai/api/v1"
        model = "anthropic/claude-3-haiku-20240307"
    elif settings.llm_grok_api_key:
        api_key = settings.llm_grok_api_key
        base_url = "https://api.x.ai/v1"
        model = "grok-beta"

    if not api_key:
        raise HTTPException(
            status_code=500,
            detail="No LLM API key configured. Add keys in Settings or environment variables.",
        )

    client = AsyncOpenAI(base_url=base_url, api_key=api_key)

    prompt = f"""
    You are an expert astronomical AI classifier. Analyze the following candidate detection metrics and classify it as either 'confirmed' (likely real asteroid/object) or 'rejected' (likely artifact/noise).
    
    Metrics:
    - Confidence Score: {candidate.confidence_score}
    - Motion Speed (px/frame): {candidate.motion_speed}
    - Flux: {candidate.flux}
    - SNR: {candidate.snr}
    - Detection Method: {candidate.detection_method}
    - Notes: {candidate.notes}
    
    Respond ONLY with a JSON object in this format: {{"classification": "confirmed" | "rejected", "notes": "brief reason why"}}
    """

    try:
        response = await client.chat.completions.create(
            model=model,
            messages=[{"role": "user", "content": prompt}],
        )
        import json

        content = response.choices[0].message.content
        # Try to parse JSON from the response
        try:
            result = json.loads(content)
        except json.JSONDecodeError:
            # Try to extract JSON from markdown code block
            import re

            match = re.search(r"\{[^}]+\}", content)
            if match:
                result = json.loads(match.group())
            else:
                result = {"classification": "flagged", "notes": content[:200]}

        candidate.metadata_json = {
            **(candidate.metadata_json or {}),
            "ai_suggestion": dict(
                model=model,
                suggestion=str(result.get("classification", "flagged")),
                reason=str(result.get("notes", ""))[:2000],
            ),
        }
        await session.commit()

        return candidate
    except Exception as e:
        logger.error(f"AI Classification failed: {e}")
        raise HTTPException(
            status_code=500, detail=f"AI Classification failed: {str(e)}"
        )


@router.post("/{candidate_id}/verify", response_model=CandidateResponse)
async def verify(candidate_id: int, session: AsyncSession = Depends(get_session)):
    import asyncio
    from app.db.models import Frame
    from astrax_engine.analysis.verification import verify_candidate

    candidate = await get_candidate(candidate_id, session)
    frame = await session.get(Frame, candidate.frame_id)
    if candidate.ra is None or candidate.dec is None or not frame.date_obs:
        raise HTTPException(422, "Celestial WCS and observation time required")
    result = await asyncio.to_thread(
        verify_candidate, candidate.ra, candidate.dec, frame.date_obs
    )
    candidate.metadata_json = {**(candidate.metadata_json or {}), "skybot": result}
    await session.commit()
    return candidate


@router.get("/{candidate_id}/track")
async def track(candidate_id: int, session: AsyncSession = Depends(get_session)):
    from app.db.models import Frame

    row = await get_candidate(candidate_id, session)
    meta = row.metadata_json or {}
    if not meta.get("track_id") or not meta.get("run_id"):
        return []
    query = (
        select(Candidate, Frame)
        .join(Frame, Candidate.frame_id == Frame.id)
        .where(
            Candidate.dataset_id == row.dataset_id,
            Candidate.metadata_json["run_id"].as_integer() == meta["run_id"],
            Candidate.metadata_json["track_id"].as_integer() == meta["track_id"],
        )
        .order_by(Frame.frame_index)
    )
    return [
        dict(
            id=c.id,
            frame=f.frame_index,
            flux=c.flux,
            time=f.date_obs,
            ra=c.ra,
            dec=c.dec,
            x=c.x_centroid,
            y=c.y_centroid,
            snr=c.snr,
        )
        for c, f in await session.execute(query)
    ]


@router.get("/{candidate_id}/orbit")
async def candidate_orbit(candidate_id: int, session: AsyncSession = Depends(get_session)):
    """Compute or return Preliminary Orbit Determination (POD) for a candidate tracklet."""
    import asyncio
    from app.db.models import Frame
    from astrax_engine.analysis.orbit import estimate_orbit

    row = await get_candidate(candidate_id, session)
    meta = row.metadata_json or {}
    if not meta.get("track_id") or not meta.get("run_id"):
        return {
            "status": "insufficient_arc",
            "observations_count": 1,
            "note": "Tracklet linkage required for orbit determination.",
            "estimated_elements": {"a": None, "e": None, "i": None},
        }
    query = (
        select(Candidate, Frame)
        .join(Frame, Candidate.frame_id == Frame.id)
        .where(
            Candidate.dataset_id == row.dataset_id,
            Candidate.metadata_json["run_id"].as_integer() == meta["run_id"],
            Candidate.metadata_json["track_id"].as_integer() == meta["track_id"],
        )
        .order_by(Frame.frame_index)
    )
    obs = [
        {"ra": c.ra, "dec": c.dec, "time": f.date_obs}
        for c, f in await session.execute(query)
        if f.date_obs
    ]
    result = await asyncio.to_thread(estimate_orbit, obs)
    if result is None:
        return {
            "status": "insufficient_arc",
            "observations_count": len(obs),
            "note": "At least three distinct observation epochs are required.",
            "estimated_elements": {"a": None, "e": None, "i": None},
        }
    return result
