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

On one fixed DSS background, fusion recovered **46 of 62** simulated observations with **3 false positives**. The CNN proposal method recovered 45 with the same false-positive count. Adding DAOStarFinder recovered one more observation and increased median latency from 3.66 to 20.66 ms per frame. This small experiment does not establish survey performance.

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
- **Inspector** renders a float32 image with GPU stretch controls, a centroid marker and pixel readout. Save an annotated PNG or review the candidate and its track.
- **Catalogue review** sends a selected position and timestamp to SkyBoT on request. The geocentric search produces possible associations requiring independent verification.
- **Exports** include CSV, full JSON review records, FITS tables and PDF observation logs.
- **Solar system** uses a bundled [JPL Horizons](https://ssd.jpl.nasa.gov/horizons/) snapshot for 2026. Inspect eight planets, Ceres, Eros and Vesta. The path segments join five-day samples in the heliocentric ecliptic frame. Select a planet to orbit it, drag to change perspective, or switch to Orbit overview. Surface maps by [Solar System Scope](https://www.solarsystemscope.com/textures/) under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Body sizes and rotation rates are illustrative. Asteroids use lunar texture stand-ins.

![Saturn and its rings](docs/solar.png)

![Earth with cloud cover and night lights](docs/earth.png)

## Scientific and deployment boundaries

Use registered frames in chronological filename order. Motion is measured in pixels per frame. Instrumental magnitudes have no absolute zero point. Observation spans are reported without inventing orbital elements. No candidate orbit determination or validated ADES submission is provided.

The default installation is a private, single-workspace application. Keep it on loopback. See [security and data handling](SECURITY.md) before considering remote use.

Source-mask and photometry workflows drew inspiration from [astro_rcnn](https://github.com/burke86/astro_rcnn) and [astrokit](https://github.com/typpo/astrokit). See [LICENSE](LICENSE).
