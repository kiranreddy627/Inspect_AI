# InspectAI

InspectAI is a local-first manufacturing quality dashboard based on the supplied project documentation. It includes a Flask API, SQLite persistence, station telemetry and alerts, a guarded image-inspection endpoint, batch summaries, p-chart SPC, defect Pareto reporting, CSV export, and a responsive dashboard.

## Run locally

InspectAI supports Python 3.10 through 3.13. The project pins Python 3.13 as its default and uses `uv` to select a compatible interpreter and install the dependencies consistently across machines.

```powershell
py -m pip install uv
uv sync
uv run --directory backend python app.py
```

`uv sync` will use or install Python 3.13 based on `.python-version`. To use another supported version, run `uv sync --python 3.10` (or `3.11`/`3.12`), then start the app with the same version selected: `uv run --python 3.10 --directory backend python app.py`.

Open [http://127.0.0.1:5000](http://127.0.0.1:5000). A clearly marked synthetic demo dataset is seeded into `backend/inspectai.db` the first time the app starts. Set `INSPECTAI_SEED_DEMO=false` to disable demo seeding for a fresh database. Demo readings and results are illustrative, not deployment measurements.

## Image classifier

The inspection API validates JPEG, PNG, and WebP files up to 10 MB, applies a brightness/sharpness quality gate, extracts HOG/LBP and image statistics, and uses a Gradient Boosting classifier when a trained model is present. Passing the image-quality gate only means the image is suitable for analysis; it is not a defect prediction. If there is no trained model, the API reports `classifier_available: false` and `manual_review_reason: "classifier_unavailable"` rather than presenting a 0% score as a prediction. If the quality check fails, the top prediction is below 65% confidence, or the classifier returns an unsupported class, the unit is recorded as **Manual Hold** with the corresponding review reason. No image is saved after inspection.

Prepare labeled training images in this layout, with actual `Good` examples from the product line:

```text
backend/data/training/
  Good/
  Scratch/
  Crack/
  Dent/
  Stain/
```

Train the local model:

```powershell
uv run --directory backend python train_model.py --dataset data/training
```

The model is written to `backend/models/defect_classifier.joblib`; restart the app to load it. Treat this baseline as a prototype and validate it with a held-out, representative, labeled set before production use.

### Kaggle synthetic prototype model

The [Synthetic Industrial Metal Surface Defects dataset on Kaggle](https://www.kaggle.com/datasets/tatheerabbas/synthetic-industrial-metal-surface-defects) provides 15,000 procedurally generated, grayscale images under CC BY 4.0. Training maps its labels as `Normal → Good`, `Scratch → Scratch`, `Crack → Crack`, `Rust → Stain`, and `Hole → Dent`. Rust/Stain and Hole/Dent are approximate mappings, not equivalent defect labels. These generated images are suitable for a prototype only; the resulting model is not validated on real production-camera images. The model stores this provenance and the UI warns about the limitation.

Configure Kaggle API credentials locally (do not commit the token), then download and train:

```powershell
uv tool run --with six --from kaggle kaggle datasets download -d tatheerabbas/synthetic-industrial-metal-surface-defects -p backend\data\raw --unzip
uv run --directory backend python train_model.py --dataset data\raw\industrial_defect_dataset --dataset-source kaggle-synthetic
```

The trainer uses Kaggle's provided train/validation split, prints holdout metrics, and saves `backend/models/defect_classifier.joblib`. Restart the app after training. Attribute Tatheer Abbas and the CC BY 4.0 dataset when redistributing or using the dataset-derived model.

### Other Kaggle data

The [NEU Surface Defect Database on Kaggle](https://www.kaggle.com/datasets/kaustubhdikshit/neu-surface-defect-database) is a possible source for defect examples. The listing reports an **unknown license**, contains six defect-only labels (no `Good` class), and its download requires Kaggle access. For these reasons, this repository does not redistribute or automatically download its images. Review the current dataset terms and labels before using it, keep downloaded data local, and add appropriately labeled, permitted `Good` images before training this five-class classifier. Kaggle CLI usage (after setting up your own Kaggle credentials):

```powershell
kaggle datasets download -d kaustubhdikshit/neu-surface-defect-database -p backend/data/raw --unzip
```

The NEU labels are not a direct one-to-one match for InspectAI's five output classes; curate and document any label mapping rather than assuming it.

## API

- `GET /api/health` — service and model status
- `GET, POST /api/stations` — list or register stations
- `POST /api/telemetry` — validate and store station readings and alerts
- `POST /api/inspect` — multipart upload (`image`, `station_id`, optional `batch_code`)
- `GET /api/batches` — batch disposition counts
- `GET /api/spc` or `/api/spc/<batch_range>` — p-chart points, limits, and defect Pareto counts
- `GET /api/alerts` — recent station alerts
- `GET /api/export-csv` — export readings, inspections, batches, rejects, and alerts
- `GET /api/dashboard` — dashboard aggregates

Telemetry JSON example:

```json
{
  "station_id": "STN-01",
  "speed_mps": 0.45,
  "throughput_upm": 42,
  "lux": 820,
  "temp_c": 37.5,
  "camera_ok": true,
  "frame_id": "F-004217",
  "ts": "2026-12-06T09:15:00Z"
}
```

## Tests

```powershell
uv run --directory backend python -m unittest discover -s tests -v
```

The initial version exposes REST telemetry ingestion; an MQTT broker bridge, hardware triggers/diverter control, authentication, and a production-trained model are deployment integrations, not included hardware capabilities.
