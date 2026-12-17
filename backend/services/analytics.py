from collections import Counter
from math import sqrt

from models import Batch, Inspection

DEFECT_CLASSES = {"Scratch", "Crack", "Dent", "Stain"}


def batch_summary(batch):
    inspections = batch.inspections
    total = len(inspections)
    passes = sum(item.disposition == "Pass" for item in inspections)
    rework = sum(item.disposition == "Rework" for item in inspections)
    rejects = sum(item.disposition == "Reject" for item in inspections)
    held = sum(item.disposition == "Manual Hold" for item in inspections)
    defects = sum(item.predicted_class in DEFECT_CLASSES for item in inspections)
    return {
        "id": batch.id,
        "batch_code": batch.batch_code,
        "station_id": batch.station.station_id if batch.station else None,
        "line": batch.line,
        "started_at": batch.started_at.isoformat(),
        "total": total,
        "pass": passes,
        "rework": rework,
        "reject": rejects,
        "manual_hold": held,
        "defects": defects,
        "defect_fraction": round(defects / total, 4) if total else 0,
    }


def spc_report(batches):
    summaries = [batch_summary(batch) for batch in batches]
    completed = sorted(
        (summary for summary in summaries if summary["total"]),
        key=lambda summary: summary["started_at"],
    )
    baseline_size = min(10, max(1, len(completed) // 2)) if completed else 0
    baseline = completed[:baseline_size]
    center_line = _defect_fraction(baseline)
    candidates = [
        point
        for point in baseline
        if _outside_control_limits(point, center_line)
    ]
    phase1_excluded = []
    if candidates and len(candidates) < len(baseline):
        phase1_excluded = candidates
        excluded_codes = {point["batch_code"] for point in phase1_excluded}
        baseline = [point for point in baseline if point["batch_code"] not in excluded_codes]
        center_line = _defect_fraction(baseline)

    points = []
    for summary in completed:
        sample_size = summary["total"]
        sigma = sqrt(center_line * (1 - center_line) / sample_size) if sample_size else 0
        upper = min(1.0, center_line + 3 * sigma)
        lower = max(0.0, center_line - 3 * sigma)
        fraction = summary["defect_fraction"]
        points.append(
            {
                **summary,
                "center_line": round(center_line, 4),
                "ucl": round(upper, 4),
                "lcl": round(lower, 4),
                "out_of_control": fraction > upper or fraction < lower,
            }
        )

    defect_counts = Counter()
    for batch in batches:
        defect_counts.update(
            inspection.predicted_class
            for inspection in batch.inspections
            if inspection.predicted_class in DEFECT_CLASSES
        )
    return {
        "center_line": round(center_line, 4),
        "baseline_batches": [summary["batch_code"] for summary in baseline],
        "phase1_excluded": [summary["batch_code"] for summary in phase1_excluded],
        "points": points,
        "pareto": [
            {"defect_class": defect, "count": count}
            for defect, count in defect_counts.most_common()
        ],
    }


def _defect_fraction(summaries):
    units = sum(summary["total"] for summary in summaries)
    defects = sum(summary["defects"] for summary in summaries)
    return defects / units if units else 0


def _outside_control_limits(summary, center_line):
    sample_size = summary["total"]
    sigma = (center_line * (1 - center_line) / sample_size) ** 0.5 if sample_size else 0
    upper = min(1.0, center_line + 3 * sigma)
    lower = max(0.0, center_line - 3 * sigma)
    return summary["defect_fraction"] > upper or summary["defect_fraction"] < lower


def query_batches(limit=20, station_id=None):
    query = Batch.query
    if station_id:
        query = query.join(Batch.station).filter_by(station_id=station_id)
    return query.order_by(Batch.started_at.desc()).limit(limit).all()


def inspection_counts():
    return {
        "total": Inspection.query.count(),
        "pass": Inspection.query.filter_by(disposition="Pass").count(),
        "rework": Inspection.query.filter_by(disposition="Rework").count(),
        "reject": Inspection.query.filter_by(disposition="Reject").count(),
        "manual_hold": Inspection.query.filter_by(disposition="Manual Hold").count(),
    }
