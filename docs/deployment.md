# Local development

Use Python 3.12 and Node.js 20.9 or newer. From the repository root create and activate a virtual environment. In PowerShell activation is `.venv/Scripts/Activate.ps1`.

```sh
python -m venv .venv
# Activate the environment before proceeding.
python -m pip install -r backend/requirements.txt -e ./engine
npm ci --prefix frontend
python -m uvicorn app.main:app --app-dir backend --host 127.0.0.1 --port 8000
```

In another terminal run `npm run dev --prefix frontend`. Open http://127.0.0.1:3000/detection and http://127.0.0.1:8000/api/docs. Without a broker, the local API uses SQLite and in-process tasks. Stopping it interrupts those tasks.

## Checks

From the root in PowerShell with the environment active run the following.

```powershell
$env:PYTHONPATH = "backend;engine;."
python -m pytest engine/tests tests/integration
npm run lint --prefix frontend
npm run build --prefix frontend
Set-Location frontend
node node_modules/@playwright/test/cli.js test tests/observatory.spec.ts --timeout=50000
```

The browser check needs Chrome and both servers running with local demo access. It creates a simulated observation and marks one detection flagged. The API tests use temporary SQLite databases. See [benchmark instructions](benchmarks.md) to train and evaluate the optional research pipeline.

## Services

Compose binds the UI and API to loopback and uses PostgreSQL, a persistent Redis queue and a Celery detection worker sharing the observation volume. Indexing and export still run in the API. Compose credentials are development defaults. Set GIT_COMMIT when starting the API and worker for revision metadata. The run manifest hashes the ordered file digests and records engine version, parameters and model hash. Replay uses the installed software and refuses changed file contents. Compare both manifests before interpreting differences.

Set ASTRAX_IMPORT_ROOT to a dedicated folder to allow local folder import. Uploads default to 512 MiB with 2 GiB total declared ZIP expansion and 4,096 archive entries. The optional ASTRAX_WORKSPACE_KEY enables the /login page and bearer authentication. Use ASTRAX_SECURE_COOKIE=false only for local HTTP. Use the same hostname for both services. Prometheus data is available at /metrics.

To refresh known solar-system positions run `python -m benchmarks.horizons` from the root with internet access. It queries JPL Horizons sequentially and validates target names and sample counts before replacing vectors.json.
