# CutoutNet-ResSE-v2 (synthetic-v1 bundle)

This experimental seven-way classifier was trained on CPU with Residual Squeeze-and-Excitation (SE) convolution blocks, an auxiliary MLP, and a fusion head combining pooled image features, speed, and central difference flux. Inputs are normalized science, reference and difference cutouts, each 17×17 pixels. The speed input in the generator is random and independent of class. Do not infer that the model learned kinematics.

Training used 4,200 procedurally generated examples, 840 validation examples and 840 test examples with independent seeds 42, 43 and 44. Each split uses the same multi-regime shape generator (SNR 3.2–24 with optional sky background gradients). Classes are moving-like point source, star, galaxy, cosmic ray, streak, hot pixel and artifact. The generator produces balanced labels. The loss uses inverse frequency weights with label smoothing (0.02), cosine LR scheduling, and dihedral augmentations (rotations + flips).

The training command fits one temperature on validation logits, saves the confusion matrix and moving-class precision-recall samples to model.json, and emits a Grad-CAM array for one test example. It compares PyTorch and ONNX predictions on eight examples. The [bundled report](../../backend/models/synthetic-v1/model.json) includes all class scores. High synthetic accuracy is expected because many classes have distinct procedural shapes.

To initialize from a compatible encoder use `python -m ml.train --transfer outputs/v1/encoder.pt --out outputs/v2`. This is an optional warm start. The distributed weights were trained from scratch. Runtime verifies the model hash and label order against the bundled metadata.

The interactive path uses the opposite end of the sequence as a reference and skips edges and incompatible shapes. The benchmark uses a dedicated clean reference. Domain shift can yield extreme scores. Do not treat these scores as measured probabilities of asteroid identity. Real supervised training and field-disjoint testing remain outstanding.

## Training from reviewed observations

Use one completed detection run per dataset. Label each eligible observation in the inspector with exactly one of `moving`, `star`, `galaxy`, `cosmic_ray`, `streak`, `hot_pixel` and `artifact`. Confirm or reject it. A rejection alone does not label the artifact. Disable motion filtering when collecting stationary classes.

Create a private JSON array of objects like `{"dataset_id":12,"run_id":27,"field":"field-A","split":"train"}`. Assign each field to exactly one of train, validation and test. Include all classes in every partition. Keep observations of the same sky region under one consistent field name. The exporter checks field labels, sequence IDs, repeated identical exposures and run hashes. It cannot detect renamed fields or reprocessed copies.

With the backend on PYTHONPATH and the same database and storage configuration, run the following.

```sh
python -m ml.reviewed private-manifest.json outputs/reviews.npz
python -m ml.train --reviewed outputs/reviews.npz --transfer outputs/v1/encoder.pt --out outputs/reviewed-v1
```

Evaluate held-out reports and review source provenance before considering model promotion. Training does not replace the bundled model.
The original PyTorch state dictionaries and sample Grad-CAM array are bundled in backend/models/synthetic-v1 alongside the ONNX file. Use encoder.pt there for a warm start without rebuilding the initial checkpoint.
