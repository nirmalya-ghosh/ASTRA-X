import time
import xml.etree.ElementTree as ET

import numpy as np
from astropy.io import fits
from astropy.wcs import WCS
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.config import settings
from app.db import models
from app.main import app


def _make_wcs_fits_sequence(folder, n_frames=5):
    files = []
    wcs = WCS(naxis=2)
    wcs.wcs.crpix = [64.0, 64.0]
    wcs.wcs.cdelt = [-0.0005, 0.0005]
    wcs.wcs.crval = [180.0, 12.0]
    wcs.wcs.ctype = ["RA---TAN", "DEC--TAN"]

    rng = np.random.default_rng(123)
    yy, xx = np.indices((128, 128))
    for i in range(n_frames):
        img = rng.normal(100.0, 2.0, size=(128, 128)).astype(np.float32)
        # Two stationary stars + one moving object
        for sx, sy, amp in [(30.0, 30.0, 450.0), (95.0, 85.0, 400.0)]:
            img += amp * np.exp(-((xx - sx) ** 2 + (yy - sy) ** 2) / 3.0)
        mx, my = 40.0 + 4.5 * i, 50.0 + 1.5 * i
        img += 350.0 * np.exp(-((xx - mx) ** 2 + (yy - my) ** 2) / 3.0)
        hdr = wcs.to_header()
        hdr["DATE-OBS"] = f"2026-06-{10 + i:02d}T03:00:00"
        hdr["FILTER"] = "r"
        p = folder / f"obs_{i:02d}.fits"
        fits.PrimaryHDU(data=img, header=hdr).writeto(p, overwrite=True)
        files.append(p)
    return files


def test_auth_isolation_ades_orbit_ml_and_grounded_assistant(tmp_path, monkeypatch):
    db = create_async_engine("sqlite+aiosqlite:///" + str(tmp_path / "adv.db"))
    monkeypatch.setattr(models, "engine", db)
    monkeypatch.setattr(
        models, "async_session", async_sessionmaker(db, expire_on_commit=False)
    )
    for key in ("data_dir", "upload_dir", "cache_dir", "export_dir"):
        monkeypatch.setattr(settings, key, tmp_path / key)
    monkeypatch.setattr(settings, "secure_cookie", False)
    monkeypatch.setattr(settings, "writes_per_minute", 200)

    with TestClient(app) as client:
        api = "/api/v1"

        # 1. Register user A and upload a WCS FITS zip
        reg_a = client.post(
            f"{api}/auth/register",
            json={"username": "astronomer_a", "password": "password123"},
        )
        assert reg_a.status_code == 201, reg_a.text
        token_a = reg_a.json()["token"]
        headers_a = {"Authorization": f"Bearer {token_a}"}

        me = client.get(f"{api}/auth/me", headers=headers_a)
        assert me.status_code == 200
        assert me.json()["username"] == "astronomer_a"

        seq_dir = tmp_path / "seq"
        seq_dir.mkdir()
        fits_files = _make_wcs_fits_sequence(seq_dir, n_frames=5)
        import zipfile

        zip_path = tmp_path / "seq.zip"
        with zipfile.ZipFile(zip_path, "w") as zf:
            for f in fits_files:
                zf.write(f, f.name)

        with open(zip_path, "rb") as fh:
            up = client.post(
                f"{api}/datasets",
                files={"file": ("seq.zip", fh, "application/zip")},
                data={"name": "Multi-night WCS Sequence"},
                headers=headers_a,
            )
        assert up.status_code == 201, up.text
        ds_id = up.json()["id"]

        for _ in range(50):
            st = client.get(f"{api}/datasets/{ds_id}", headers=headers_a).json()["status"]
            if st == "ready":
                break
            time.sleep(0.1)
        assert st == "ready"

        # 2. Register user B and verify dataset ownership isolation (403)
        reg_b = client.post(
            f"{api}/auth/register",
            json={"username": "astronomer_b", "password": "password123"},
        )
        assert reg_b.status_code == 201
        headers_b = {"Authorization": f"Bearer {reg_b.json()['token']}"}
        assert client.get(f"{api}/datasets/{ds_id}", headers=headers_b).status_code == 403
        assert client.delete(f"{api}/datasets/{ds_id}", headers=headers_b).status_code == 403

        # 3. Run detection and verify per-stage telemetry + score_breakdown
        det = client.post(
            f"{api}/detection/run",
            json={
                "dataset_id": ds_id,
                "min_persistence": 4,
                "enable_false_positive_filter": False,
            },
            headers=headers_a,
        )
        assert det.status_code == 202
        task_id = det.json()["id"]
        for _ in range(120):
            task = client.get(f"{api}/tasks/{task_id}", headers=headers_a).json()
            if task["status"] in ("completed", "failed"):
                break
            time.sleep(0.1)
        assert task["status"] == "completed", task
        stage_names = [s["stage"] for s in task["result_json"]["stages"]]
        assert "source_detection" in stage_names
        assert "motion_tracking" in stage_names

        cands = client.get(
            f"{api}/candidates", params={"run_id": task_id}, headers=headers_a
        ).json()["candidates"]
        assert len(cands) >= 1
        cid = cands[0]["id"]
        assert "score_breakdown" in (cands[0]["metadata_json"] or {})

        # 4. Orbit endpoint & ML status / Grad-CAM endpoints
        orb = client.get(f"{api}/candidates/{cid}/orbit", headers=headers_a)
        assert orb.status_code == 200
        assert "estimated_elements" in orb.json()

        ml_st = client.get(f"{api}/ml/status", headers=headers_a)
        assert ml_st.status_code == 200
        assert len(ml_st.json()["model"]["labels"]) == 7

        gcam = client.get(f"{api}/ml/gradcam/{cid}", headers=headers_a)
        assert gcam.status_code == 200
        assert len(gcam.json()["heatmap"]) > 0

        # 5. Grounded assistant chat & explain
        chat = client.post(
            f"{api}/assistant/chat",
            json={"message": f"Summarize AX-{cid}"},
            headers=headers_a,
        )
        assert chat.status_code == 200
        assert f"AX-{cid}" in chat.json()["content"]

        # 6. Validated MPC ADES PSV and XML exports
        for fmt, check in [
            ("ades_psv", lambda raw: b"# version=2022" in raw and b"! mpcCode G96" in raw),
            ("ades_xml", lambda raw: ET.fromstring(raw.decode()).tag == "ades"),
        ]:
            exp = client.post(
                f"{api}/export",
                json={"dataset_id": ds_id, "format": fmt, "observatory_code": "G96"},
                headers=headers_a,
            )
            assert exp.status_code == 202, exp.text
            tid = exp.json()["task_id"]
            for _ in range(50):
                st = client.get(f"{api}/export/{tid}/status", headers=headers_a).json()
                if st["status"] in ("completed", "failed"):
                    break
                time.sleep(0.1)
            assert st["status"] == "completed", st
            dl = client.get(f"{api}/export/{tid}/download", headers=headers_a)
            assert dl.status_code == 200
            assert check(dl.content), dl.content[:200]
