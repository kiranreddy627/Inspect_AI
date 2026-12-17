from datetime import datetime, timezone

from flask_sqlalchemy import SQLAlchemy

db = SQLAlchemy()


def utc_now():
    return datetime.now(timezone.utc)


class Station(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    station_id = db.Column(db.String(40), unique=True, nullable=False, index=True)
    line = db.Column(db.String(80), nullable=False)
    location = db.Column(db.String(120), nullable=True)
    product_type = db.Column(db.String(120), nullable=True)
    camera_model = db.Column(db.String(120), nullable=True)
    rated_throughput_upm = db.Column(db.Float, nullable=False, default=50)
    status = db.Column(db.String(20), nullable=False, default="Normal")
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utc_now)
    readings = db.relationship("StationReading", backref="station", lazy=True)
    inspections = db.relationship("Inspection", backref="station", lazy=True)


class StationReading(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    station_id = db.Column(db.Integer, db.ForeignKey("station.id"), nullable=False, index=True)
    speed_mps = db.Column(db.Float, nullable=False)
    throughput_upm = db.Column(db.Float, nullable=False)
    lux = db.Column(db.Float, nullable=False)
    temp_c = db.Column(db.Float, nullable=False)
    camera_ok = db.Column(db.Boolean, nullable=False)
    frame_id = db.Column(db.String(100), nullable=True)
    status = db.Column(db.String(20), nullable=False)
    recorded_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utc_now, index=True)


class Batch(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    batch_code = db.Column(db.String(80), unique=True, nullable=False, index=True)
    station_id = db.Column(db.Integer, db.ForeignKey("station.id"), nullable=True)
    line = db.Column(db.String(80), nullable=True)
    started_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utc_now, index=True)
    station = db.relationship("Station")
    inspections = db.relationship("Inspection", backref="batch", lazy=True)


class Inspection(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    station_id = db.Column(db.Integer, db.ForeignKey("station.id"), nullable=False, index=True)
    batch_id = db.Column(db.Integer, db.ForeignKey("batch.id"), nullable=True, index=True)
    predicted_class = db.Column(db.String(40), nullable=False)
    confidence = db.Column(db.Float, nullable=False)
    disposition = db.Column(db.String(30), nullable=False)
    manual_review = db.Column(db.Boolean, nullable=False, default=False)
    source = db.Column(db.String(20), nullable=False, default="camera")
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utc_now, index=True)


class RejectLog(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    inspection_id = db.Column(db.Integer, db.ForeignKey("inspection.id"), nullable=False, unique=True)
    station_id = db.Column(db.Integer, db.ForeignKey("station.id"), nullable=False)
    batch_id = db.Column(db.Integer, db.ForeignKey("batch.id"), nullable=True)
    defect_class = db.Column(db.String(40), nullable=False)
    action = db.Column(db.String(80), nullable=False)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utc_now, index=True)
    inspection = db.relationship("Inspection")
    station = db.relationship("Station")
    batch = db.relationship("Batch")


class Alert(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    station_id = db.Column(db.Integer, db.ForeignKey("station.id"), nullable=True, index=True)
    severity = db.Column(db.String(20), nullable=False)
    category = db.Column(db.String(60), nullable=False)
    message = db.Column(db.String(240), nullable=False)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utc_now, index=True)
    station = db.relationship("Station")
