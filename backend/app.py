import csv
import os
from datetime import datetime, timezone
from io import BytesIO, StringIO
from pathlib import Path

from flask import Flask, current_app, jsonify, render_template, request, send_file

from models import Alert, Batch, Inspection, RejectLog, Station, StationReading, db, utc_now
from seed_demo import seed_demo_data
from services.analytics import batch_summary, inspection_counts, query_batches, spc_report
from services.classifier import (
    CONFIDENCE_THRESHOLD,
    InvalidImage,
    classify_image,
    decode_image,
    image_quality,
    load_classifier,
)

DEFECT_DISPOSITIONS = {
    "Good": "Pass",
    "Scratch": "Rework",
    "Stain": "Rework",
    "Crack": "Reject",
    "Dent": "Reject",
}


def create_app(test_config=None):
    app = Flask(
        __name__,
        template_folder="../frontend/templates",
        static_folder="../frontend/static",
    )
    default_db = Path(__file__).with_name("inspectai.db")
    app.config.from_mapping(
        SQLALCHEMY_DATABASE_URI=os.environ.get(
            "DATABASE_URL", f"sqlite:///{default_db.as_posix()}"
        ),
        SQLALCHEMY_TRACK_MODIFICATIONS=False,
        MAX_CONTENT_LENGTH=10 * 1024 * 1024,
        MODEL_PATH=os.environ.get(
            "INSPECTAI_MODEL", str(Path(__file__).parent / "models" / "defect_classifier.joblib")
        ),
        SEED_DEMO_DATA=os.environ.get("INSPECTAI_SEED_DEMO", "true").lower() == "true",
    )
    if test_config:
        app.config.update(test_config)
    db.init_app(app)
    app.extensions["defect_classifier"] = load_classifier(app.config["MODEL_PATH"])

    with app.app_context():
        db.create_all()
        if app.config["SEED_DEMO_DATA"]:
            seed_demo_data()

    @app.errorhandler(413)
    def request_too_large(_error):
        return jsonify({"error": "Request is too large; maximum upload size is 10 MB."}), 413

    @app.get("/")
    def dashboard():
        return render_template("dashboard.html")

    @app.get("/api/health")
    def health():
        return jsonify({"status": "ok", "model_loaded": current_app.extensions["defect_classifier"] is not None})

    @app.get("/api/dashboard")
    def dashboard_data():
        classifier = current_app.extensions["defect_classifier"]
        counts = inspection_counts()
        stations = (
            Station.query.order_by(Station.station_id)
            .all()
        )
        station_data = []
        for station in stations:
            reading = (
                StationReading.query.filter_by(station_id=station.id)
                .order_by(StationReading.recorded_at.desc())
                .first()
            )
            station_data.append(station_to_dict(station, reading))
        return jsonify(
            {
                "kpis": counts,
                "stations": station_data,
                "batches": [batch_summary(batch) for batch in query_batches(limit=12)],
                "spc": spc_report(query_batches(limit=20)),
                "alerts": [alert_to_dict(alert) for alert in Alert.query.order_by(Alert.created_at.desc()).limit(8)],
                "recent_inspections": [
                    inspection_to_dict(item)
                    for item in Inspection.query.order_by(Inspection.created_at.desc()).limit(8)
                ],
                "model_loaded": classifier is not None,
                "model_metadata": classifier_metadata(classifier),
            }
        )

    @app.route("/api/stations", methods=["GET", "POST"])
    def stations():
        if request.method == "GET":
            return jsonify(
                [
                    station_to_dict(
                        station,
                        StationReading.query.filter_by(station_id=station.id)
                        .order_by(StationReading.recorded_at.desc())
                        .first(),
                    )
                    for station in Station.query.order_by(Station.station_id)
                ]
            )
        payload = request.get_json(silent=True) or {}
        station_id = str(payload.get("station_id", "")).strip()
        line = str(payload.get("line", "")).strip()
        if not station_id or not line:
            return jsonify({"error": "station_id and line are required."}), 400
        if Station.query.filter_by(station_id=station_id).first():
            return jsonify({"error": f"Station {station_id} already exists."}), 409
        rated = payload.get("rated_throughput_upm", 50)
        if not is_finite_number(rated) or float(rated) <= 0:
            return jsonify({"error": "rated_throughput_upm must be a positive number."}), 400
        station = Station(
            station_id=station_id,
            line=line,
            location=optional_string(payload.get("location")),
            product_type=optional_string(payload.get("product_type")),
            camera_model=optional_string(payload.get("camera_model")),
            rated_throughput_upm=float(rated),
        )
        db.session.add(station)
        db.session.commit()
        return jsonify(station_to_dict(station)), 201

    @app.post("/api/telemetry")
    def telemetry():
        payload = request.get_json(silent=True)
        if not isinstance(payload, dict):
            return jsonify({"error": "A JSON telemetry object is required."}), 400
        station_id = str(payload.get("station_id", "")).strip()
        station = Station.query.filter_by(station_id=station_id).first()
        if station is None:
            return jsonify({"error": f"Unknown station: {station_id or '(missing)' }."}), 404
        numeric_fields = ("speed_mps", "throughput_upm", "lux", "temp_c")
        if any(not is_finite_number(payload.get(field)) for field in numeric_fields):
            return jsonify({"error": "speed_mps, throughput_upm, lux, and temp_c must be finite numbers."}), 400
        values = {field: float(payload[field]) for field in numeric_fields}
        if any(value < 0 for value in values.values()):
            return jsonify({"error": "Telemetry values cannot be negative."}), 400
        camera_ok = payload.get("camera_ok")
        if not isinstance(camera_ok, bool):
            return jsonify({"error": "camera_ok must be a boolean."}), 400
        recorded_at, timestamp_error = parse_timestamp(payload.get("ts"))
        if timestamp_error:
            return jsonify({"error": timestamp_error}), 400

        if not camera_ok or (values["throughput_upm"] == 0 and values["speed_mps"] > 0):
            status = "Critical"
            category = "camera_offline" if not camera_ok else "conveyor_jam"
            message = (
                f"Camera heartbeat lost at {station.station_id}."
                if not camera_ok
                else f"Conveyor jam suspected at {station.station_id}."
            )
        elif (
            not 600 <= values["lux"] <= 1000
            or values["throughput_upm"] < 0.8 * station.rated_throughput_upm
        ):
            status = "Warning"
            category = "low_illumination" if not 600 <= values["lux"] <= 1000 else "low_throughput"
            message = f"{category.replace('_', ' ').capitalize()} at {station.station_id}."
        else:
            status = "Normal"
            category = message = None

        reading = StationReading(
            station=station,
            speed_mps=values["speed_mps"],
            throughput_upm=values["throughput_upm"],
            lux=values["lux"],
            temp_c=values["temp_c"],
            camera_ok=camera_ok,
            frame_id=optional_string(payload.get("frame_id")),
            status=status,
            recorded_at=recorded_at,
        )
        station.status = status
        db.session.add(reading)
        if category:
            db.session.add(
                Alert(station=station, severity=status, category=category, message=message, created_at=recorded_at)
            )
        db.session.commit()
        return jsonify({"reading": reading_to_dict(reading), "station": station_to_dict(station, reading)}), 201

    @app.post("/api/inspect")
    def inspect():
        image_file = request.files.get("image")
        if image_file is None:
            return jsonify({"error": "Upload an image using the 'image' field."}), 400
        try:
            image = decode_image(image_file.read())
        except InvalidImage as exc:
            return jsonify({"error": str(exc)}), 400

        station_id = request.form.get("station_id", "").strip()
        station = Station.query.filter_by(station_id=station_id).first()
        if station is None:
            return jsonify({"error": "Provide a registered station_id."}), 400
        quality = image_quality(image)
        classifier = current_app.extensions["defect_classifier"]
        if not quality["accepted"]:
            defect_class, confidence = "Uncertain", 0.0
            manual_review_reason = "image_quality_failed"
        elif classifier is None:
            defect_class, confidence = "Uncertain", 0.0
            manual_review_reason = "classifier_unavailable"
        else:
            defect_class, confidence = classify_image(
                image, classifier
            )
            if confidence < CONFIDENCE_THRESHOLD:
                manual_review_reason = "low_confidence"
            elif defect_class not in DEFECT_DISPOSITIONS:
                manual_review_reason = "unsupported_class"
            else:
                manual_review_reason = None
        if manual_review_reason:
            disposition = "Manual Hold"
            manual_review = True
        else:
            disposition = DEFECT_DISPOSITIONS[defect_class]
            manual_review = False

        batch_code = optional_string(request.form.get("batch_code"))
        batch = None
        if batch_code:
            batch = Batch.query.filter_by(batch_code=batch_code).first()
            if batch is None:
                batch = Batch(batch_code=batch_code, station=station, line=station.line)
                db.session.add(batch)
                db.session.flush()

        inspection = Inspection(
            station=station,
            batch=batch,
            predicted_class=defect_class,
            confidence=confidence,
            disposition=disposition,
            manual_review=manual_review,
        )
        db.session.add(inspection)
        db.session.flush()
        if disposition == "Reject":
            db.session.add(
                RejectLog(
                    inspection=inspection,
                    station=station,
                    batch=batch,
                    defect_class=defect_class,
                    action="Reject diverter",
                )
            )
            db.session.add(
                Alert(
                    station=station,
                    severity="Warning",
                    category="defect_reject",
                    message=f"{defect_class} detected at {station.station_id}; unit rejected.",
                )
            )
        db.session.commit()
        return jsonify(
            {
                **inspection_to_dict(inspection),
                "quality": quality,
                "confidence_threshold": CONFIDENCE_THRESHOLD,
                "classifier_available": classifier is not None,
                "manual_review_reason": manual_review_reason,
                "model_metadata": classifier_metadata(classifier),
                "diverter_action": (
                    "reject" if disposition == "Reject" else "rework" if disposition == "Rework" else "none"
                ),
            }
        ), 201

    @app.get("/api/batches")
    def batches():
        limit = bounded_int(request.args.get("limit"), default=50, minimum=1, maximum=200)
        return jsonify([batch_summary(batch) for batch in query_batches(limit=limit)])

    @app.get("/api/spc")
    @app.get("/api/spc/<int:batch_range>")
    def spc(batch_range=None):
        limit = bounded_int(
            request.args.get("limit"),
            default=batch_range or 20,
            minimum=1,
            maximum=200,
        )
        return jsonify(spc_report(query_batches(limit=limit)))

    @app.get("/api/alerts")
    def alerts():
        limit = bounded_int(request.args.get("limit"), default=50, minimum=1, maximum=200)
        records = Alert.query.order_by(Alert.created_at.desc()).limit(limit).all()
        return jsonify([alert_to_dict(alert) for alert in records])

    @app.get("/api/export-csv")
    def export_csv():
        output = StringIO()
        writer = csv.writer(output)
        writer.writerow(["Record ID", "Type", "Station / Batch", "Summary", "Metrics", "Severity", "Timestamp"])
        for reading in StationReading.query.order_by(StationReading.recorded_at).all():
            writer.writerow(
                [reading.id, "Reading", reading.station.station_id, f"Station status: {reading.status}",
                 f"speed={reading.speed_mps}; throughput={reading.throughput_upm}; lux={reading.lux}",
                 reading.status, reading.recorded_at.isoformat()]
            )
        for item in Inspection.query.order_by(Inspection.created_at).all():
            writer.writerow(
                [item.id, "Inspection", item.station.station_id, f"{item.predicted_class} / {item.disposition}",
                 f"confidence={item.confidence:.3f}; batch={item.batch.batch_code if item.batch else ''}",
                 "Manual review" if item.manual_review else "", item.created_at.isoformat()]
            )
        for batch in Batch.query.order_by(Batch.started_at).all():
            summary = batch_summary(batch)
            writer.writerow(
                [batch.id, "Batch", batch.batch_code, f"{summary['total']} inspected",
                 f"pass={summary['pass']}; rework={summary['rework']}; reject={summary['reject']}",
                 "", batch.started_at.isoformat()]
            )
        for item in RejectLog.query.order_by(RejectLog.created_at).all():
            writer.writerow(
                [item.id, "Reject", item.station.station_id, item.defect_class, item.action,
                 "Reject", item.created_at.isoformat()]
            )
        for alert in Alert.query.order_by(Alert.created_at).all():
            writer.writerow(
                [alert.id, "Alert", alert.station.station_id if alert.station else "",
                 alert.message, alert.category, alert.severity, alert.created_at.isoformat()]
            )
        output.seek(0)
        return send_file(
            BytesIO(output.getvalue().encode("utf-8-sig")),
            mimetype="text/csv",
            as_attachment=True,
            download_name="inspectai_history.csv",
        )

    return app


def is_finite_number(value):
    if isinstance(value, bool):
        return False
    try:
        return float(value) == float(value) and abs(float(value)) != float("inf")
    except (TypeError, ValueError):
        return False


def optional_string(value):
    if value is None:
        return None
    value = str(value).strip()
    return value or None


def bounded_int(value, default, minimum, maximum):
    try:
        return max(minimum, min(maximum, int(value)))
    except (TypeError, ValueError):
        return default


def parse_timestamp(value):
    if value is None:
        return utc_now(), None
    try:
        timestamp = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        if timestamp.tzinfo is None:
            timestamp = timestamp.replace(tzinfo=timezone.utc)
        return timestamp, None
    except ValueError:
        return None, "ts must be an ISO 8601 timestamp."


def station_to_dict(station, reading=None):
    return {
        "station_id": station.station_id,
        "line": station.line,
        "location": station.location,
        "product_type": station.product_type,
        "camera_model": station.camera_model,
        "rated_throughput_upm": station.rated_throughput_upm,
        "status": station.status,
        "latest_reading": reading_to_dict(reading) if reading else None,
    }


def reading_to_dict(reading):
    return {
        "speed_mps": reading.speed_mps,
        "throughput_upm": reading.throughput_upm,
        "lux": reading.lux,
        "temp_c": reading.temp_c,
        "camera_ok": reading.camera_ok,
        "frame_id": reading.frame_id,
        "status": reading.status,
        "recorded_at": reading.recorded_at.isoformat(),
    }


def inspection_to_dict(item):
    return {
        "id": item.id,
        "station_id": item.station.station_id,
        "batch_code": item.batch.batch_code if item.batch else None,
        "predicted_class": item.predicted_class,
        "confidence": round(item.confidence, 4),
        "disposition": item.disposition,
        "manual_review": item.manual_review,
        "source": item.source,
        "created_at": item.created_at.isoformat(),
    }


def classifier_metadata(classifier):
    metadata = getattr(classifier, "inspectai_metadata", None)
    return metadata if isinstance(metadata, dict) else None


def alert_to_dict(alert):
    return {
        "id": alert.id,
        "station_id": alert.station.station_id if alert.station else None,
        "severity": alert.severity,
        "category": alert.category,
        "message": alert.message,
        "created_at": alert.created_at.isoformat(),
    }


if __name__ == "__main__":
    debug = os.environ.get("FLASK_DEBUG", "false").lower() == "true"
    create_app().run(host="127.0.0.1", port=int(os.environ.get("PORT", "5000")), debug=debug)
