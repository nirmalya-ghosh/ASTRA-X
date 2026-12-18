"""
AstraX AI — AI Assistant API Router
Provides observation-grounded scientific chat, candidate explanations, and observation reports.
"""

import logging
import re
import uuid
from datetime import datetime
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.db.models import Candidate, ChatMessage, Dataset, Frame, ProcessingTask, get_session
from app.models.schemas import ChatRequest, ChatResponse, ReportRequest

logger = logging.getLogger("astrax.assistant")
router = APIRouter()


async def _gather_observation_context(
    session: AsyncSession,
    message: str,
    context: Optional[dict],
) -> dict:
    """Fetch real database measurements referenced by context or prompt text."""
    grounded: dict = dict(context or {})

    candidate_id = grounded.get("candidate_id")
    if candidate_id is None:
        m = re.search(r"(?:AX-|candidate\s*#?)(\d+)", message, re.IGNORECASE)
        if m:
            candidate_id = int(m.group(1))

    dataset_id = grounded.get("dataset_id")
    if dataset_id is None:
        m = re.search(r"dataset\s*#?(\d+)", message, re.IGNORECASE)
        if m:
            dataset_id = int(m.group(1))

    if candidate_id is not None:
        cand = await session.get(Candidate, int(candidate_id))
        if cand:
            frame = await session.get(Frame, cand.frame_id)
            ds = await session.get(Dataset, cand.dataset_id)
            meta = cand.metadata_json or {}
            grounded["candidate_measurements"] = {
                "candidate_id": cand.id,
                "dataset_id": cand.dataset_id,
                "dataset_name": ds.name if ds else None,
                "frame_index": frame.frame_index if frame else None,
                "date_obs": frame.date_obs if frame else None,
                "x_centroid": cand.x_centroid,
                "y_centroid": cand.y_centroid,
                "ra_deg": cand.ra,
                "dec_deg": cand.dec,
                "snr": cand.snr,
                "flux": cand.flux,
                "magnitude": cand.magnitude,
                "motion_px_frame": cand.motion_speed,
                "motion_arcsec_hour": meta.get("motion_arcsec_hour"),
                "linear_rms_px": meta.get("linear_rms_px"),
                "detection_count": cand.detection_count,
                "persistence_score": cand.persistence_score,
                "confidence_score": cand.confidence_score,
                "classification": cand.classification,
                "skybot": meta.get("skybot"),
                "synthetic_model_scores": meta.get("synthetic_model_scores"),
                "score_breakdown": meta.get("score_breakdown"),
                "arc": meta.get("arc"),
            }
            if dataset_id is None:
                dataset_id = cand.dataset_id

    if dataset_id is not None:
        ds = await session.get(Dataset, int(dataset_id))
        if ds:
            top_cands = (
                await session.scalars(
                    select(Candidate)
                    .where(Candidate.dataset_id == ds.id)
                    .order_by(desc(Candidate.confidence_score))
                    .limit(5)
                )
            ).all()
            grounded["dataset_summary"] = {
                "dataset_id": ds.id,
                "name": ds.name,
                "status": ds.status,
                "file_count": ds.file_count,
                "top_candidates": [
                    {
                        "id": c.id,
                        "confidence": c.confidence_score,
                        "snr": c.snr,
                        "detection_count": c.detection_count,
                        "motion_speed": c.motion_speed,
                        "classification": c.classification,
                    }
                    for c in top_cands
                ],
            }
    else:
        latest_tasks = (
            await session.scalars(
                select(ProcessingTask)
                .where(ProcessingTask.task_type == "detection")
                .order_by(desc(ProcessingTask.created_at))
                .limit(3)
            )
        ).all()
        if latest_tasks:
            grounded["recent_runs"] = [
                {
                    "task_id": t.id,
                    "dataset_id": t.dataset_id,
                    "status": t.status,
                    "total_candidates": (t.result_json or {}).get("total_candidates"),
                    "models_used": (t.result_json or {}).get("models_used"),
                }
                for t in latest_tasks
            ]

    return grounded


def _synthesize_grounded_fallback(message: str, grounded: dict, provider_note: str) -> str:
    """Return a strictly data-grounded scientific summary when no external LLM key is active."""
    cm = grounded.get("candidate_measurements")
    if cm:
        parts = [
            f"Candidate AX-{cm['candidate_id']} (Dataset #{cm['dataset_id']}) appeared in {cm['detection_count']} observation(s)"
            + (f" at pixel ({cm['x_centroid']:.2f}, {cm['y_centroid']:.2f})." if cm.get("x_centroid") is not None else "."),
        ]
        if cm.get("ra_deg") is not None and cm.get("dec_deg") is not None:
            parts.append(f"Sky position: RA {cm['ra_deg']:.6f} deg, Dec {cm['dec_deg']:.6f} deg.")
        if cm.get("snr") is not None:
            parts.append(f"Measured SNR: {cm['snr']:.2f}; net flux: {cm.get('flux')}.")
        if cm.get("motion_arcsec_hour") is not None:
            parts.append(f"Measured angular motion: {cm['motion_arcsec_hour']:.2f} arcsec/hr.")
        elif cm.get("motion_px_frame") is not None:
            parts.append(f"Measured image-plane motion: {cm['motion_px_frame']:.3f} px/frame.")
        if cm.get("linear_rms_px") is not None:
            parts.append(f"Linear track residual RMS: {cm['linear_rms_px']:.3f} px.")
        skybot = cm.get("skybot")
        if isinstance(skybot, dict):
            parts.append(f"SkyBoT check status: {skybot.get('status')} ({skybot.get('reason', '')}).")
        arc = cm.get("arc")
        if isinstance(arc, dict):
            parts.append(f"Orbit determination status: {arc.get('status')} ({arc.get('note', '')}).")
        parts.append(
            f"Current review label: {cm['classification']}. Manual astrometric & visual verification recommended. ({provider_note})"
        )
        return " ".join(parts)

    ds = grounded.get("dataset_summary")
    if ds:
        top = ds.get("top_candidates") or []
        top_str = (
            ", ".join(
                f"AX-{c['id']} (score {c['confidence']:.3f}, SNR {c['snr']:.1f}, {c['detection_count']} obs)"
                if c.get("snr") is not None
                else f"AX-{c['id']} (score {c['confidence']:.3f})"
                for c in top
            )
            if top
            else "none yet"
        )
        return (
            f"Dataset #{ds['dataset_id']} ({ds['name']}) has status '{ds['status']}' with {ds['file_count']} file(s). "
            f"Top candidates: {top_str}. ({provider_note})"
        )

    runs = grounded.get("recent_runs")
    if runs:
        run_str = "; ".join(
            f"Run #{r['task_id']} on dataset #{r['dataset_id']} [{r['status']}, {r.get('total_candidates') or 0} candidates]"
            for r in runs
        )
        return (
            f"Latest observatory runs: {run_str}. "
            f"Reference a candidate like 'AX-1' or 'dataset 1' for detailed measurements. ({provider_note})"
        )

    return (
        f"No matching observation records found in the workspace yet. Run detection on a dataset or click 'Try sample observation', "
        f"then ask about a specific candidate (e.g., AX-1). ({provider_note})"
    )


@router.post("/chat", response_model=ChatResponse)
async def chat(
    body: ChatRequest,
    session: AsyncSession = Depends(get_session),
):
    """Send a message to the AI assistant grounded in workspace measurements."""
    session_id = body.session_id or str(uuid.uuid4())

    user_msg = ChatMessage(
        session_id=session_id,
        role="user",
        content=body.message,
        context_json=body.context,
    )
    session.add(user_msg)

    grounded = await _gather_observation_context(session, body.message, body.context)

    try:
        response_text = await _generate_response(
            body.message, session_id, grounded, body.provider
        )
    except Exception as e:
        logger.error(f"LLM error: {e}")
        response_text = _synthesize_grounded_fallback(
            body.message, grounded, f"LLM provider unavailable: {e}"
        )

    assistant_msg = ChatMessage(
        session_id=session_id,
        role="assistant",
        content=response_text,
    )
    session.add(assistant_msg)

    return ChatResponse(
        session_id=session_id,
        role="assistant",
        content=response_text,
        created_at=datetime.utcnow(),
    )


@router.post("/explain")
async def explain_candidate(
    candidate_id: int,
    session: AsyncSession = Depends(get_session),
):
    """Get a measurement-grounded explanation of a candidate detection."""
    candidate = await session.get(Candidate, candidate_id)
    if not candidate:
        raise HTTPException(status_code=404, detail="Candidate not found")

    grounded = await _gather_observation_context(
        session, f"AX-{candidate_id}", {"type": "explain_candidate", "candidate_id": candidate_id}
    )

    prompt = (
        f"Explain astronomical detection candidate AX-{candidate_id} strictly from these observed measurements:\n"
        f"- Position: ({candidate.x_centroid:.2f}, {candidate.y_centroid:.2f})\n"
        f"- Confidence Score: {candidate.confidence_score:.3f}\n"
        f"- SNR: {candidate.snr or 'N/A'}\n"
        f"- Motion Speed: {candidate.motion_speed or 'N/A'} px/frame\n"
        f"- Observations: {candidate.detection_count}\n"
        f"- FWHM: {candidate.fwhm or 'N/A'}\n"
        f"What could this object be, and what follow-up checks should the reviewer run?"
    )

    try:
        response = await _generate_response(prompt, "explain", grounded)
    except Exception as e:
        response = _synthesize_grounded_fallback(prompt, grounded, str(e))

    return {"candidate_id": candidate_id, "explanation": response, "measurements": grounded.get("candidate_measurements")}


@router.post("/report")
async def generate_report(
    body: ReportRequest,
    session: AsyncSession = Depends(get_session),
):
    """Generate a grounded Markdown observation report."""
    if body.format != "markdown":
        raise HTTPException(422, "Only Markdown is supported here")
    ds = await session.get(Dataset, body.dataset_id)
    if not ds:
        raise HTTPException(404, "Dataset not found")
    query = select(Candidate).where(Candidate.dataset_id == body.dataset_id)
    if body.candidate_ids is not None:
        query = query.where(Candidate.id.in_(body.candidate_ids))
    rows = (await session.scalars(query.order_by(Candidate.id))).all()
    lines = [
        f"# Dataset {body.dataset_id} ({ds.name}) observation log",
        f"{len(rows)} detections recorded. Scores are heuristic and require manual astrometric review.",
        "",
        "|ID|Frame ID|RA|Dec|SNR|Motion (px/frame)|Obs|Score|Review|",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    lines.extend(
        f"|AX-{c.id}|{c.frame_id}|{c.ra}|{c.dec}|{c.snr}|{c.motion_speed}|{c.detection_count}|{c.confidence_score}|{c.classification}|"
        for c in rows
    )
    return {"status": "completed", "report": "\n".join(lines)}


@router.get("/history")
async def get_chat_history(
    session_id: str,
    limit: int = 50,
    session: AsyncSession = Depends(get_session),
):
    """Get chat history for a session."""
    result = await session.execute(
        select(ChatMessage)
        .where(ChatMessage.session_id == session_id)
        .order_by(ChatMessage.created_at)
        .limit(limit)
    )
    messages = result.scalars().all()

    return [
        ChatResponse(
            session_id=msg.session_id,
            role=msg.role,
            content=msg.content,
            created_at=msg.created_at,
        )
        for msg in messages
    ]


async def _generate_response(
    message: str, session_id: str, context: dict = None, provider: str = None
) -> str:
    """Generate an LLM response using the configured provider, with grounded local fallback."""
    active_provider = provider or settings.llm_provider
    context = context or {}

    try:
        if active_provider == "gemini":
            if not settings.llm_gemini_api_key:
                return _synthesize_grounded_fallback(message, context, "Gemini API key not configured")
            return await _call_gemini(message, context)
        elif active_provider == "openai":
            if not settings.llm_openai_api_key:
                return _synthesize_grounded_fallback(message, context, "OpenAI API key not configured")
            return await _call_openai(message, context)
        elif active_provider == "anthropic":
            if not settings.llm_anthropic_api_key:
                return _synthesize_grounded_fallback(message, context, "Anthropic API key not configured")
            return await _call_anthropic(message, context)
        elif active_provider == "openrouter":
            if not settings.llm_openrouter_api_key:
                return _synthesize_grounded_fallback(message, context, "OpenRouter API key not configured")
            return await _call_openrouter(message, context)
        elif active_provider == "deepseek":
            if not settings.llm_deepseek_api_key:
                return _synthesize_grounded_fallback(message, context, "DeepSeek API key not configured")
            return await _call_deepseek(message, context)
        elif active_provider == "grok":
            if not settings.llm_grok_api_key:
                return _synthesize_grounded_fallback(message, context, "Grok API key not configured")
            return await _call_grok(message, context)
        else:
            return _synthesize_grounded_fallback(message, context, f"Unknown LLM provider: {active_provider}")
    except Exception as e:
        return _synthesize_grounded_fallback(message, context, f"Provider {active_provider} error: {e}")


async def _call_gemini(message: str, context: dict = None) -> str:
    """Call Google Gemini API."""
    import google.generativeai as genai

    genai.configure(api_key=settings.llm_gemini_api_key)
    model = genai.GenerativeModel(settings.llm_model or "gemini-2.0-flash")

    system_prompt = _get_system_prompt(context)
    response = model.generate_content(f"{system_prompt}\n\nUser: {message}")
    return response.text


async def _call_openai(message: str, context: dict = None) -> str:
    """Call OpenAI-compatible API."""
    from openai import AsyncOpenAI

    client = AsyncOpenAI(
        api_key=settings.llm_openai_api_key,
        base_url=settings.llm_base_url or "https://api.openai.com/v1",
    )

    response = await client.chat.completions.create(
        model=settings.llm_model or "gpt-4o",
        messages=[
            {"role": "system", "content": _get_system_prompt(context)},
            {"role": "user", "content": message},
        ],
    )
    return response.choices[0].message.content


async def _call_anthropic(message: str, context: dict = None) -> str:
    """Call Anthropic API."""
    import anthropic

    client = anthropic.AsyncAnthropic(api_key=settings.llm_anthropic_api_key)
    response = await client.messages.create(
        model=settings.llm_model or "claude-sonnet-4-20250514",
        max_tokens=2048,
        system=_get_system_prompt(context),
        messages=[{"role": "user", "content": message}],
    )
    return response.content[0].text


async def _call_openrouter(message: str, context: dict = None) -> str:
    """Call OpenRouter API (OpenAI-compatible)."""
    from openai import AsyncOpenAI

    client = AsyncOpenAI(
        api_key=settings.llm_openrouter_api_key,
        base_url="https://openrouter.ai/api/v1",
    )

    response = await client.chat.completions.create(
        model=settings.llm_model or "anthropic/claude-sonnet-4-20250514",
        messages=[
            {"role": "system", "content": _get_system_prompt(context)},
            {"role": "user", "content": message},
        ],
    )
    return response.choices[0].message.content


async def _call_deepseek(message: str, context: dict = None) -> str:
    """Call DeepSeek API."""
    from openai import AsyncOpenAI

    client = AsyncOpenAI(
        api_key=settings.llm_deepseek_api_key,
        base_url="https://api.deepseek.com",
    )

    response = await client.chat.completions.create(
        model="deepseek-chat",
        messages=[
            {"role": "system", "content": _get_system_prompt(context)},
            {"role": "user", "content": message},
        ],
    )
    return response.choices[0].message.content


async def _call_grok(message: str, context: dict = None) -> str:
    """Call Grok (xAI) API."""
    from openai import AsyncOpenAI

    client = AsyncOpenAI(
        api_key=settings.llm_grok_api_key,
        base_url="https://api.x.ai/v1",
    )

    response = await client.chat.completions.create(
        model="grok-beta",
        messages=[
            {"role": "system", "content": _get_system_prompt(context)},
            {"role": "user", "content": message},
        ],
    )
    return response.choices[0].message.content


def _get_system_prompt(context: dict = None) -> str:
    """Get the system prompt for the AI assistant."""
    base = (
        "You are AstraX AI Assistant, an expert in astronomical observation and image analysis. "
        "You help researchers analyze FITS astronomical datasets, understand detections, "
        "evaluate candidate moving objects, and draft observation reports. "
        "Strictly ground every numerical claim in the observed measurements provided in context; "
        "never fabricate numbers or claim an object is a confirmed asteroid without independent verification. "
        "Use clear, professional language appropriate for astronomers and researchers."
    )
    if context:
        base += f"\n\nObserved workspace measurements: {context}"
    return base
