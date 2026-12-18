"""
AstraX Engine — Exporters
Export candidates and reports to CSV, JSON, PDF, and validated MPC ADES (PSV & XML).
"""

import csv
import io
import json
import logging
import re
import xml.etree.ElementTree as ET
from typing import Any, Dict, List, Optional

logger = logging.getLogger("astrax.engine.io.exporters")

MPC_STATION_RE = re.compile(r"^[A-Z0-9]{3}$")


def export_candidates_csv(candidates: List[Dict[str, Any]]) -> str:
    """Export candidates to CSV string."""
    if not candidates:
        return ""

    output = io.StringIO()
    keys = list(candidates[0].keys())

    writer = csv.DictWriter(output, fieldnames=keys)
    writer.writeheader()
    for cand in candidates:
        writer.writerow(cand)

    return output.getvalue()


def export_candidates_json(candidates: List[Dict[str, Any]]) -> str:
    """Export candidates to JSON string."""
    return json.dumps(candidates, indent=2)


def _format_ades_time(raw_time: str) -> str:
    from astropy.time import Time

    t = Time(str(raw_time).strip())
    iso = t.utc.isot
    return iso if iso.endswith("Z") else f"{iso}Z"


def validate_ades_records(
    candidates: List[Dict[str, Any]],
    observatory_code: str = "500",
    observer: str = "AstraX Observer",
    measurer: str = "AstraX Engine",
    ast_cat: str = "Gaia3",
) -> List[Dict[str, Any]]:
    """Validate and normalize candidate detections into MPC ADES 2022 optical records."""
    stn = observatory_code.strip().upper()
    if not MPC_STATION_RE.match(stn):
        raise ValueError(f"Invalid MPC observatory station code: {observatory_code!r}")
    if not observer.strip() or not measurer.strip():
        raise ValueError("Observer and measurer names are required for ADES submissions")

    records: List[Dict[str, Any]] = []
    for cand in candidates:
        ra = cand.get("ra")
        dec = cand.get("dec")
        obs_time = cand.get("obs_time") or cand.get("date_obs")
        if ra is None or dec is None or not obs_time:
            continue

        ra_f = float(ra)
        dec_f = float(dec)
        if not (0.0 <= ra_f < 360.0):
            raise ValueError(f"RA out of ADES range [0, 360): {ra_f}")
        if not (-90.0 <= dec_f <= 90.0):
            raise ValueError(f"Dec out of ADES range [-90, 90]: {dec_f}")

        obs_iso = _format_ades_time(obs_time)
        meta = cand.get("metadata_json") or {}
        track_id = meta.get("track_id") or cand.get("id")
        trk_sub = f"AX{int(track_id):05d}"[:8]

        snr = cand.get("snr")
        rms_ast = round(max(0.05, 1.5 / max(float(snr or 10.0), 1.0)), 3)
        mag = cand.get("magnitude")
        rms_mag = round(max(0.02, 1.086 / max(float(snr or 10.0), 1.0)), 3) if mag is not None else None

        records.append(
            {
                "permID": "",
                "provID": "",
                "trkSub": trk_sub,
                "mode": "CCD",
                "stn": stn,
                "obsTime": obs_iso,
                "ra": f"{ra_f:.7f}",
                "dec": f"{dec_f:+.7f}",
                "rmsRA": f"{rms_ast:.3f}",
                "rmsDec": f"{rms_ast:.3f}",
                "astCat": ast_cat,
                "mag": f"{float(mag):.2f}" if mag is not None else "",
                "band": str(cand.get("filter_name") or "G")[:4] if mag is not None else "",
                "rmsMag": f"{rms_mag:.3f}" if rms_mag is not None else "",
                "photCat": "Gaia3" if mag is not None else "",
                "notes": "",
                "remarks": f"ASTRA-X candidate {cand.get('id')} ({cand.get('classification', 'unreviewed')})",
            }
        )

    if not records:
        raise ValueError(
            "ADES export requires at least one candidate with celestial RA/Dec WCS and DATE-OBS timestamp"
        )
    return records


def export_ades_psv(
    candidates: List[Dict[str, Any]],
    observatory_code: str = "500",
    observer: str = "AstraX Observer",
    measurer: str = "AstraX Engine",
    ast_cat: str = "Gaia3",
) -> str:
    """Export validated detections as MPC ADES 2022 Pipe-Separated Values (PSV)."""
    records = validate_ades_records(
        candidates,
        observatory_code=observatory_code,
        observer=observer,
        measurer=measurer,
        ast_cat=ast_cat,
    )
    cols = [
        "permID",
        "provID",
        "trkSub",
        "mode",
        "stn",
        "obsTime",
        "ra",
        "dec",
        "rmsRA",
        "rmsDec",
        "astCat",
        "mag",
        "band",
        "rmsMag",
        "photCat",
        "notes",
        "remarks",
    ]
    lines = [
        "# version=2022",
        "# observatory",
        f"! mpcCode {observatory_code.strip().upper()}",
        "# submitter",
        f"! name {observer.strip()}",
        "# observers",
        f"! name {observer.strip()}",
        "# measurers",
        f"! name {measurer.strip()}",
        "# software",
        "! astrometry ASTRA-X",
        "|".join(cols),
    ]
    for rec in records:
        lines.append("|".join(str(rec[c]).replace("|", "/") for c in cols))
    output = "\n".join(lines) + "\n"
    # Validate round-trip structure
    header_line = next(line for line in lines if line.startswith("permID|"))
    expected_pipes = header_line.count("|")
    for data_line in lines[lines.index(header_line) + 1 :]:
        if data_line.count("|") != expected_pipes:
            raise ValueError("ADES PSV column count mismatch")
    return output


def export_ades_xml(
    candidates: List[Dict[str, Any]],
    observatory_code: str = "500",
    observer: str = "AstraX Observer",
    measurer: str = "AstraX Engine",
    ast_cat: str = "Gaia3",
) -> str:
    """Export validated detections as MPC ADES 2022 XML."""
    records = validate_ades_records(
        candidates,
        observatory_code=observatory_code,
        observer=observer,
        measurer=measurer,
        ast_cat=ast_cat,
    )
    root = ET.Element("ades", version="2022")
    block = ET.SubElement(root, "obsBlock")
    ctx = ET.SubElement(block, "obsContext")

    obs_el = ET.SubElement(ctx, "observatory")
    ET.SubElement(obs_el, "mpcCode").text = observatory_code.strip().upper()
    sub_el = ET.SubElement(ctx, "submitter")
    ET.SubElement(sub_el, "name").text = observer.strip()
    obs_people = ET.SubElement(ctx, "observers")
    ET.SubElement(obs_people, "name").text = observer.strip()
    meas_people = ET.SubElement(ctx, "measurers")
    ET.SubElement(meas_people, "name").text = measurer.strip()

    obs_data = ET.SubElement(block, "obsData")
    for rec in records:
        optical = ET.SubElement(obs_data, "optical")
        for tag in ("trkSub", "mode", "stn", "obsTime", "ra", "dec", "rmsRA", "rmsDec", "astCat"):
            ET.SubElement(optical, tag).text = str(rec[tag])
        for opt_tag in ("mag", "band", "rmsMag", "photCat", "remarks"):
            if rec[opt_tag]:
                ET.SubElement(optical, opt_tag).text = str(rec[opt_tag])

    ET.indent(root, space="  ")
    xml_str = '<?xml version="1.0" encoding="UTF-8"?>\n' + ET.tostring(root, encoding="unicode") + "\n"
    # Validate XML well-formedness & record count
    parsed = ET.fromstring(xml_str)
    if len(parsed.findall(".//optical")) != len(records):
        raise ValueError("ADES XML validation failed: optical record count mismatch")
    return xml_str


def generate_pdf_report(dataset_info: Dict[str, Any], candidates: List[Dict[str, Any]]) -> bytes:
    """
    Generate a PDF report.
    Note: Requires reportlab installed.
    """
    try:
        from reportlab.lib.pagesizes import letter
        from reportlab.pdfgen import canvas

        buf = io.BytesIO()
        c = canvas.Canvas(buf, pagesize=letter)
        width, height = letter

        c.setFont("Helvetica-Bold", 18)
        c.drawString(50, height - 50, "AstraX AI Observation Report")

        c.setFont("Helvetica", 12)
        c.drawString(50, height - 80, f"Dataset: {dataset_info.get('name', 'Unknown')}")
        c.drawString(50, height - 100, f"Frames: {dataset_info.get('file_count', 0)}")
        c.drawString(50, height - 120, f"Total Candidates: {len(candidates)}")

        c.setFont("Helvetica-Bold", 14)
        c.drawString(50, height - 160, "Top Confirmed Candidates")

        c.setFont("Helvetica", 10)
        y = height - 180

        confirmed = [cand for cand in candidates if cand.get("classification") == "confirmed"]
        confirmed.sort(key=lambda x: x.get("confidence_score", 0), reverse=True)

        for cand in confirmed[:10]:
            if y < 50:
                c.showPage()
                y = height - 50

            text = (
                f"ID: {cand.get('id')} | Score: {cand.get('confidence_score', 0):.2f} | "
                f"Pos: ({cand.get('x_centroid', 0):.1f}, {cand.get('y_centroid', 0):.1f}) | "
                f"Motion: ({cand.get('motion_dx', 0):.2f}, {cand.get('motion_dy', 0):.2f})"
            )
            c.drawString(50, y, text)
            y -= 20

        c.save()
        buf.seek(0)
        return buf.read()

    except ImportError:
        logger.error("reportlab not installed. Cannot generate PDF report.")
        return b""
    except Exception as e:
        logger.error(f"Failed to generate PDF report: {e}")
        return b""
