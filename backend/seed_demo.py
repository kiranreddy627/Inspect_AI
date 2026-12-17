import random
from datetime import timedelta

from models import Alert, Batch, Inspection, Station, StationReading, db, utc_now


def seed_demo_data():
    now = utc_now()
    if Station.query.first():
        future_demo_inspections = Inspection.query.filter(
            Inspection.source == "demo",
            Inspection.created_at > now,
        ).all()
        for inspection in future_demo_inspections:
            inspection.created_at = now - timedelta(seconds=1)
        if future_demo_inspections:
            db.session.commit()
        return False

    randomizer = random.Random(15)
    stations = [
        Station(
            station_id=f"STN-0{index}",
            line="A" if index < 3 else "B",
            location=f"Inspection Cell {index}",
            product_type="Aluminium panel",
            camera_model="USB3 Industrial Camera",
            rated_throughput_upm=50,
            status="Critical" if index == 5 else ("Warning" if index == 3 else "Normal"),
        )
        for index in range(1, 6)
    ]
    db.session.add_all(stations)
    db.session.flush()

    readings = [
        (0.50, 46, 845, 35, True, "Normal"),
        (0.48, 44, 790, 37, True, "Normal"),
        (0.45, 31, 540, 38.5, True, "Warning"),
        (0.52, 48, 880, 36, True, "Normal"),
        (0.00, 0, 0, 40, False, "Critical"),
    ]
    for station, values in zip(stations, readings):
        speed, throughput, lux, temperature, camera_ok, status = values
        db.session.add(
            StationReading(
                station=station,
                speed_mps=speed,
                throughput_upm=throughput,
                lux=lux,
                temp_c=temperature,
                camera_ok=camera_ok,
                frame_id=f"DEMO-{station.station_id}",
                status=status,
                recorded_at=now - timedelta(minutes=2),
            )
        )
        if status != "Normal":
            db.session.add(
                Alert(
                    station=station,
                    severity=status,
                    category="camera_offline" if not camera_ok else "low_illumination",
                    message=(
                        f"Camera heartbeat lost at {station.station_id}."
                        if not camera_ok
                        else f"Illumination below target at {station.station_id}."
                    ),
                    created_at=now - timedelta(minutes=2),
                )
            )

    for batch_number in range(1, 13):
        station = stations[(batch_number - 1) % 4]
        batch = Batch(
            batch_code=f"DEMO-{now:%Y%m%d}-{batch_number:02d}",
            station=station,
            line=station.line,
            started_at=now - timedelta(hours=12 - batch_number, minutes=20),
        )
        db.session.add(batch)
        db.session.flush()
        defect_rate = 0.05 if batch_number <= 8 else 0.14
        for _ in range(20):
            if randomizer.random() < defect_rate:
                defect = randomizer.choices(
                    ["Scratch", "Crack", "Dent", "Stain"],
                    weights=[25, 20, 35, 20],
                )[0]
                disposition = "Rework" if defect in {"Scratch", "Stain"} else "Reject"
                confidence = round(randomizer.uniform(0.72, 0.99), 3)
            else:
                defect = "Good"
                disposition = "Pass"
                confidence = round(randomizer.uniform(0.78, 0.99), 3)
            inspection = Inspection(
                station=station,
                batch=batch,
                predicted_class=defect,
                confidence=confidence,
                disposition=disposition,
                source="demo",
                created_at=batch.started_at + timedelta(minutes=randomizer.randrange(1, 20)),
            )
            db.session.add(inspection)
            if disposition == "Reject":
                db.session.flush()
                from models import RejectLog

                db.session.add(
                    RejectLog(
                        inspection=inspection,
                        station=station,
                        batch=batch,
                        defect_class=defect,
                        action="Demo reject diverted",
                        created_at=inspection.created_at,
                    )
                )
    db.session.commit()
    return True
