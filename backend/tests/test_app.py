import io
import tempfile
import unittest
from datetime import timedelta
from pathlib import Path

from PIL import Image

from app import create_app
from models import Inspection, db, utc_now
from seed_demo import seed_demo_data


class InspectApiTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        db_path = Path(self.temp_dir.name) / "test.db"
        self.app = create_app(
            {
                "TESTING": True,
                "SQLALCHEMY_DATABASE_URI": f"sqlite:///{db_path.as_posix()}",
                "SEED_DEMO_DATA": True,
                "MODEL_PATH": str(Path(self.temp_dir.name) / "missing-model.joblib"),
            }
        )
        self.client = self.app.test_client()

    def tearDown(self):
        with self.app.app_context():
            db.session.remove()
            db.drop_all()
            db.engine.dispose()
        self.temp_dir.cleanup()

    def test_dashboard_returns_seeded_demo_and_spc_data(self):
        response = self.client.get("/api/dashboard")
        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        self.assertEqual(len(payload["stations"]), 5)
        self.assertGreater(payload["kpis"]["total"], 0)
        self.assertTrue(payload["spc"]["points"])
        self.assertIn("model_loaded", payload)
        self.assertFalse(payload["model_loaded"])

    def test_station_registration_validates_duplicate_ids(self):
        payload = {"station_id": "STN-NEW", "line": "Line C", "rated_throughput_upm": 45}
        self.assertEqual(self.client.post("/api/stations", json=payload).status_code, 201)
        self.assertEqual(self.client.post("/api/stations", json=payload).status_code, 409)

    def test_telemetry_flags_low_illumination_and_rejects_invalid_values(self):
        response = self.client.post(
            "/api/telemetry",
            json={
                "station_id": "STN-01",
                "speed_mps": 0.4,
                "throughput_upm": 45,
                "lux": 500,
                "temp_c": 35,
                "camera_ok": True,
            },
        )
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.get_json()["reading"]["status"], "Warning")
        invalid = self.client.post(
            "/api/telemetry",
            json={
                "station_id": "STN-01",
                "speed_mps": -1,
                "throughput_upm": 45,
                "lux": 700,
                "temp_c": 35,
                "camera_ok": True,
            },
        )
        self.assertEqual(invalid.status_code, 400)

    def test_inspection_requires_supported_image_and_holds_without_model(self):
        gif_bytes = io.BytesIO()
        Image.new("RGB", (10, 10), color="white").save(gif_bytes, format="GIF")
        gif_bytes.seek(0)
        unsupported = self.client.post(
            "/api/inspect",
            data={"station_id": "STN-01", "image": (gif_bytes, "sample.gif")},
            content_type="multipart/form-data",
        )
        self.assertEqual(unsupported.status_code, 400)

        image_bytes = io.BytesIO()
        Image.effect_noise((128, 128), 35).convert("RGB").save(image_bytes, format="PNG")
        image_bytes.seek(0)
        response = self.client.post(
            "/api/inspect",
            data={"station_id": "STN-01", "batch_code": "TEST-BATCH", "image": (image_bytes, "sample.png")},
            content_type="multipart/form-data",
        )
        self.assertEqual(response.status_code, 201)
        result = response.get_json()
        self.assertEqual(result["disposition"], "Manual Hold")
        self.assertTrue(result["manual_review"])
        self.assertFalse(result["classifier_available"])
        self.assertEqual(result["manual_review_reason"], "classifier_unavailable")
        self.assertEqual(result["batch_code"], "TEST-BATCH")

    def test_new_inspection_appears_first_on_dashboard_even_with_future_demo_data(self):
        with self.app.app_context():
            future_demo = Inspection.query.filter_by(source="demo").first()
            future_demo.created_at = utc_now() + timedelta(minutes=20)
            db.session.commit()
            seed_demo_data()
            db.session.refresh(future_demo)
            self.assertLessEqual(future_demo.created_at, utc_now().replace(tzinfo=None))

        before = self.client.get("/api/dashboard").get_json()
        image_bytes = io.BytesIO()
        Image.effect_noise((128, 128), 35).convert("RGB").save(image_bytes, format="PNG")
        image_bytes.seek(0)
        response = self.client.post(
            "/api/inspect",
            data={
                "station_id": "STN-01",
                "batch_code": "LATEST-INSPECTION",
                "image": (image_bytes, "sample.png"),
            },
            content_type="multipart/form-data",
        )
        self.assertEqual(response.status_code, 201)
        created = response.get_json()

        dashboard = self.client.get("/api/dashboard").get_json()
        self.assertEqual(dashboard["kpis"]["total"], before["kpis"]["total"] + 1)
        self.assertEqual(dashboard["recent_inspections"][0]["id"], created["id"])
        self.assertEqual(dashboard["recent_inspections"][0]["batch_code"], "LATEST-INSPECTION")

    def test_spc_returns_control_limits_and_phase_one_baseline(self):
        response = self.client.get("/api/spc/12")
        self.assertEqual(response.status_code, 200)
        report = response.get_json()
        self.assertTrue(report["baseline_batches"])
        self.assertEqual(len(report["points"]), 12)
        for point in report["points"]:
            self.assertLessEqual(point["lcl"], point["center_line"])
            self.assertLessEqual(point["center_line"], point["ucl"])

    def test_csv_export_has_expected_columns(self):
        response = self.client.get("/api/export-csv")
        self.assertEqual(response.status_code, 200)
        self.assertIn("text/csv", response.content_type)
        self.assertIn(b"Record ID,Type,Station / Batch", response.data)


if __name__ == "__main__":
    unittest.main()
