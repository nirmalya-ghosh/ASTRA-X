import time

from app.config import settings
from app.db import models
from app.main import app
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine


def test_demo(tmp_path, monkeypatch):
    db = create_async_engine("sqlite+aiosqlite:///" + str(tmp_path / "test.db"))
    monkeypatch.setattr(models, "engine", db)
    monkeypatch.setattr(
        models, "async_session", async_sessionmaker(db, expire_on_commit=False)
    )
    for key in ("data_dir", "upload_dir", "cache_dir", "export_dir"):
        monkeypatch.setattr(settings, key, tmp_path / key)
    with TestClient(app) as client:
        api = "/api/v1"
        result = client.post(api + "/detection/demo")
        assert result.status_code == 202, result.text
        for _ in range(150):
            task = client.get(api + f"/tasks/{result.json()['id']}").json()
            if task["status"] in ("completed", "failed"):
                break
            time.sleep(0.1)
        assert task["status"] == "completed", task
        rows = client.get(api + "/candidates", params={"run_id": task["id"]}).json()
        assert rows["total"] == 6, rows
        c = rows["candidates"][0]
        assert c["detection_count"] == 6
        assert len(client.get(api + f"/candidates/{c['id']}/track").json()) == 6
        assert len(c["metadata_json"]["synthetic_model_scores"]) == 7
        assert c["snr"] > 0
        assert client.post(api + f"/candidates/{c['id']}/verify").status_code == 422
        assert client.get(
            api + f"/datasets/{c['dataset_id']}/frames/0/preview"
        ).content.startswith(b"\x89PNG")
        updated = client.patch(
            api + f"/candidates/{c['id']}",
            json={"classification": "flagged", "notes": "review"},
        )
        assert updated.json()["classification"] == "flagged"

        for fmt, signature in [
            ("json", b"["),
            ("csv", b"id,"),
            ("fits", b"SIMPLE"),
            ("pdf", b"%PDF"),
        ]:
            job = client.post(
                api + "/export", json=dict(format=fmt, dataset_id=c["dataset_id"])
            ).json()
            download = client.get(api + f"/export/{job['task_id']}/download")
            assert download.content.startswith(signature), download.content[:80]
        raw = client.get(api + f"/datasets/{c['dataset_id']}/frames/0/preview?raw=true")
        assert len(raw.content) == 16 + 128 * 128 * 4

        for path, body in [
            (f"/detection/{task['id']}/replay", None),
            (
                "/detection/run",
                dict(
                    dataset_id=c["dataset_id"],
                    enable_motion_detection=False,
                    enable_false_positive_filter=False,
                ),
            ),
        ]:
            launched = client.post(api + path, json=body)
            assert launched.status_code == 202
            for _ in range(120):
                run = client.get(api + f"/tasks/{launched.json()['id']}").json()
                if run["status"] in ("completed", "failed"):
                    break
                time.sleep(0.1)
            assert run["status"] == "completed", run
            assert run["result_json"]["total_candidates"] == (6 if body is None else 24)
            assert (
                run["result_json"]["manifest"]["dataset_sha256"]
                == task["result_json"]["manifest"]["dataset_sha256"]
            )
        assert (
            client.post(
                api + "/datasets", files={"file": ("../bad.fits", b"test")}
            ).status_code
            == 400
        )

        for filename, content, status in [
            ("bad.fits", b"corrupt", "error"),
            ("empty.xyz", b"", "empty"),
        ]:
            uploaded = client.post(
                api + "/datasets", files={"file": (filename, content)}
            )
            assert uploaded.status_code == 201, uploaded.text
            ds = uploaded.json()["id"]
            for _ in range(50):
                state = client.get(api + f"/datasets/{ds}").json()["status"]
                if state in {"empty", "error", "ready"}:
                    break
                time.sleep(0.1)
            assert state == status
            assert (
                client.post(api + "/detection/run", json={"dataset_id": ds}).status_code
                == 400
            )


def test_duplicate_exposure(tmp_path):
    from app.services.provenance import fingerprint
    from types import SimpleNamespace
    import pytest

    path = tmp_path / "frame.fits"
    path.write_bytes(b"same")
    with pytest.raises(ValueError, match="Duplicate"):
        fingerprint([SimpleNamespace(file_path=path)] * 2)
