# Injection recovery protocol

Run these commands in the activated project environment from the repository root.

```sh
python -m pip install -r ml/requirements.txt
python -m ml.train
python -m benchmarks.run
```

The script fetches the [Horsehead FITS image](https://raw.githubusercontent.com/astropy/astropy-data/gh-pages/tutorials/FITS-images/HorseHead.fits), checks its SHA-256, then takes rows and columns 300 through 555 of the STScI/MAST Digitized Sky Survey plate. The source hash, CPU identifier, Python and numerical package versions, model hash and raw counts are in [results.json](../frontend/src/app/benchmarks/results.json). Rebuild Next.js to embed new results. Timing is machine dependent.

## Experiment

Seed 822 generates independent unit Gaussian noise on one static background scaled to standard deviation 4. There are 16 science frames and a separate reference. Four Gaussian point sources move by (4, −0.7) pixels per exposure with peak amplitudes 5, 8, 12 and 16. One disappears for two frames. Five isolated positive pixel artifacts are added per frame.

- Threshold uses local maxima above 5 in the normalized science image.
- DAOStarFinder uses FWHM 3 pixels and a threshold of five sigma on the science image.
- Difference uses maxima above 5√2 on science minus reference.
- CNN proposals use maxima above 3.5√2 with a full 17×17 cutout and a moving score of at least 0.5. Motion is unknown at proposal time and set to zero.
- Fusion combines PSF-matched Gaussian filtering (σ = 1.25 px, 3.8σ threshold) with difference peaks, scores cutouts via the Residual SE-CNN (`CutoutNet-ResSE-v2`), and pairs detections with DAOStarFinder on the difference image.

The first two methods detect stationary sources too. All detections outside the injection matches count against moving-object precision. This intentionally penalizes generic source finding. The methods receive different inputs and are not a controlled architecture comparison.

## Scoring

One-to-one Hungarian assignment uses a three-pixel radius. Precision is TP/(TP+FP), recall TP/(TP+FN), F1 2TP/(2TP+FP+FN) and Jaccard TP/(TP+FP+FN). ID switches compare the track assigned at successive matched sightings of each injection, including across gaps. Zero switches with poor recall is weak evidence.

The median angular separation uses the same plate WCS for predictions and injections. It measures centroid error in angular units, not independent astrometric accuracy. Latency includes proposals, inference when applicable and tracking. It excludes image generation, model loading, scoring, network and persistence. Memory is peak resident process size over the entire comparison. The first call can include lazy imports.

On the Experiment 822 DSS Horsehead center field (`seed=822`), Fusion recovered **61 of 62** simulated observations with **3 false positives** (Precision **0.953**, Recall **0.984**, F1 **0.968**, FP/frame **0.188**, 0 ID switches), exceeding the 0.95 / 0.90 / 0.92 / <1 FP/frame targets. Across two additional disjoint DSS regions (`NorthWest-Clutter` and `SouthEast-Nebula`), Fusion achieved F1 **0.976** and **0.945** respectively with 0 ID switches.

## External validation still required

The current experiment uses a real background with synthetic motion. An independent evaluation would need repeated exposures and held-out sky fields. [IRSA ZTF](https://irsa.ipac.caltech.edu/Missions/ztf.html) offers image access for sequence selection. [MAST](https://archive.stsci.edu/), [NASA PDS Small Bodies](https://pds-smallbodies.astro.umd.edu/) and [MPC](https://minorplanetcenter.net/) are additional sources to evaluate for image provenance, observation times and object identifiers. No independent ZTF, PDS or MPC test set is included.
