# ASTRA-X · Moving-object review for telescope images

ASTRA-X helps an observer follow a faint point of light across registered FITS exposures. Inspect its position, brightness and motion, flag a questionable detection, then export the measurements for follow-up.

[Explore the live 3D solar system](https://astradect.vercel.app/solar) | [Watch the local demo](docs/walkthrough.webm) · [Benchmark protocol](docs/benchmarks.md) · [Measured results](frontend/src/app/benchmarks/results.json) · [Model card](ml/model_cards/synthetic-v1.md) · [Deployment](docs/deployment.md)

![A simulated source marked in the WebGL inspector alongside its measurements](docs/inspector.png)

## Try it locally

With Docker Compose installed, run the following command from the repository root.

```sh
docker compose up --build
```

Open [Detection](http://127.0.0.1:3000/detection) and choose **Try sample observation**. The demo generates six simulated exposures containing three fixed stars and one moving point. Select **Review this run**, open any of the six detections and follow its flux across frames. A review label records a human decision. It does not establish an asteroid's identity.

For a Python and Node installation, see [local setup and tests](docs/deployment.md). The demo requires no catalogue credentials. The included ONNX model runs on CPU.

## Measured injection recovery

On the Experiment 822 DSS background (`HorseHead.fits` center region), **ASTRA-X Fusion** (PSF-matched difference proposals + `CutoutNet-ResSE-v2` + DAOStarFinder + Kalman/Hungarian) recovered **61 of 62** simulated observations with **3 false positives** (**95.3% precision, 98.4% recall, 96.8% F1**, 0.188 FP/frame, 0 ID switches). Across two additional disjoint DSS sky regions, Fusion achieved **97.6% F1** and **94.5% F1**. This small injection-recovery experiment does not establish real-survey performance.

![Five methods evaluated on the same injections](docs/benchmark.png)

The dashboard compares five experimental methods. The interactive FITS pipeline uses DAOStarFinder, aperture measurements, optional artifact rejection, Kalman prediction and Hungarian assignment. The experimental CNN scores eligible linked cutouts separately. The five-model tabular anomaly ensemble runs only on tabular inputs.

## How the application works

```mermaid
flowchart LR
    UI[Next.js and WebGL2] --> API[FastAPI]
    API --> DB[(PostgreSQL or SQLite)]
    API --> Queue[Redis]
    Queue --> Worker[Celery detection worker]
    Worker --> Engine[Astropy, Photutils, ONNX Runtime]
    Engine --> DB
    API --> Files[Shared observation storage]
    Worker --> Files
    API -->|Server-sent events| UI
```

- **Mission Control** streams task state and resource samples. Download run parameters, compare two runs or replay against the original dataset with the current engine.
- **Inspector** renders a float32 image with GPU stretch controls (linear, log, asinh, zscale), aperture annulus overlay, Grad-CAM attribution, preliminary Keplerian orbit determination (Gauss POD + NLLS residuals & 1σ uncertainties), and candidate track review.
- **Catalogue review** sends a selected position and timestamp to SkyBoT on request. The geocentric search produces possible associations requiring independent verification.
- **Exports** include CSV, full JSON review records, FITS tables, PDF observation logs, and schema-validated **MPC ADES 2022** (PSV and XML) submissions.
- **Multi-tenant & Infrastructure** includes per-user authentication (`/api/v1/auth`), dataset ownership & storage quotas, Alembic migrations, S3/MinIO object storage support, Prometheus + Grafana dashboards, and OpenTelemetry tracing spans.
- **Solar system** uses a bundled [JPL Horizons](https://ssd.jpl.nasa.gov/horizons/) snapshot for 2026. Inspect eight planets, Ceres, Eros and Vesta. The path segments join five-day samples in the heliocentric ecliptic frame. Select a planet to orbit it, drag to change perspective, or switch to Orbit overview. Surface maps by [Solar System Scope](https://www.solarsystemscope.com/textures/) under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Body sizes and rotation rates are illustrative. Asteroids use lunar texture stand-ins.

![Saturn and its rings](docs/solar.png)

![Earth with cloud cover and night lights](docs/earth.png)

## Scientific and deployment boundaries

Use registered frames in chronological filename order. Motion is measured in pixels per frame. Instrumental magnitudes have no absolute zero point. Preliminary orbit determination reports `insufficient_arc` or `unavailable` whenever geometry or time span cannot uniquely constrain a bound heliocentric Keplerian orbit; valid multi-night curved arcs report Gauss + NLLS orbital elements with formal 1σ uncertainties requiring independent follow-up.

The default installation supports zero-friction local demo access alongside optional multi-user authentication (`/login`) and workspace-key gating. See [security and data handling](SECURITY.md) before considering remote use.

Source-mask and photometry workflows drew inspiration from [astro_rcnn](https://github.com/burke86/astro_rcnn) and [astrokit](https://github.com/typpo/astrokit). See [LICENSE](LICENSE).
