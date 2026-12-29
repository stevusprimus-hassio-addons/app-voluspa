# Voluspa

A Home Assistant app for event-driven face recognition and reference photo management through Ingress. Local SFace is the default. [Optional AWS Rekognition](voluspa/DOCS.md#optional-amazon-rekognition) uses local face detection and UUID-only reference identifiers.

See the [development and Edge release roadmap](ROADMAP.md).

## Local recognition prototype

Run from the repository root with Python 3.11. The CLI and [app API](voluspa/DOCS.md) use the same recognition engine.

```sh
python3.11 -m venv .venv
source .venv/bin/activate
python -m pip install -r voluspa/requirements.txt
python -m voluspa.weights
python -m unittest discover -s tests -v
```

Setup downloads and verifies [YuNet](https://github.com/opencv/opencv_zoo/tree/main/models/face_detection_yunet) and [SFace](https://github.com/opencv/opencv_zoo/tree/main/models/face_recognition_sface) against pinned SHA-256 digests. The upstream directories include MIT and Apache 2.0 licenses respectively. Review terms before packaging weights. Inference runs offline.

Place consented JPEG or PNG references under `local/people/<name>/` and separate evaluation frames under `local/probes/`. Each reference must contain exactly one detectable face. The local directory and downloaded models are ignored by Git.

```sh
python -m voluspa local/probes/door.jpg
python -m voluspa --references local/people --repeat 20 local/probes/door.jpg
VOLUSPA_TEST_IMAGE=local/people/Alex/front.jpg python -m unittest discover -s tests -v
```

Each JSON line includes boxes in original oriented pixels, name (null for unknown), raw cosine similarity (null without references) and inference timing excluding setup, enrollment and decoding. The gallery exists only in memory. Treat console output as private. The best photo per person competes against other people. The provisional minimum similarity is 0.50 and minimum lead is 0.05, adjustable with `--threshold` and `--margin`. These values require validation before use in automations. Similarity is not a calibrated probability.

The optional inference test duplicates a single-face image to check group handling and coordinate scaling. Use a roughly square, front-facing photo with one clear face. This verifies pipeline behavior only.

## Ingress development

Open the repository in its Home Assistant devcontainer. Start Supervisor with the VS Code task, install Voluspa, configure the app API key, then start the app. Use **Open Web UI** in Home Assistant. The panel requires the Supervisor proxy.

The Docker build compiles the bundled Vue UI. To type-check, build and run component tests separately, use Node 24 in `voluspa/ui` and run `npm ci`, `npm run build` and `npm test`. Rebuild the local app after changes and reload the panel.
