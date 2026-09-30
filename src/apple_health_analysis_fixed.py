#!/usr/bin/env python3
"""
Apple Health CDA analyzer
=========================

Purpose
-------
Parse Apple's export_cda.xml (HL7 CDA format) and produce a compact,
AI-oriented longitudinal health summary.

Currently supported HealthKit quantity types observed in the user's CDA:
    - HKQuantityTypeIdentifierHeartRate
    - HKQuantityTypeIdentifierOxygenSaturation
    - HKQuantityTypeIdentifierRespiratoryRate
    - HKQuantityTypeIdentifierBodyMass
    - HKQuantityTypeIdentifierHeight
    - HKQuantityTypeIdentifierBodyMassIndex

Outputs
-------
    ai_health.json
        Main AI-facing summary.

    daily_metrics.csv
        Daily aggregated metrics.

    weekly_metrics.csv
        Weekly aggregated metrics.

    monthly_metrics.csv
        Monthly aggregated metrics.

    normalized_measurements.csv
        Deduplicated and normalized measurements. Useful for debugging.

Notes
-----
- The CDA contains multiple <value> elements in an observation. The
  measurement value is taken from the <value> element having a "value"
  attribute, and its "unit" attribute.
- Oxygen saturation is exported with unit "%" but values such as 0.98.
  This analyzer normalizes it to 98.0%.
- Heart rate / respiratory rate are summarized using daily medians and
  distribution statistics because they are high-frequency measurements.
- Body mass / BMI / height are point-in-time measurements. For daily
  aggregation, the median is used when multiple measurements occur on
  the same day; "current" uses the latest measurement.
- Exact duplicate observations are removed using:
      (type, timestamp, value, unit)
  Source is intentionally excluded from the fingerprint because the same
  HealthKit measurement can appear under multiple source names.
- This is a statistical summary for longitudinal analysis, not a medical
  diagnosis.
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import statistics
import sys
import xml.etree.ElementTree as ET

from collections import Counter, defaultdict
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any


SUPPORTED_TYPES = {
    "HKQuantityTypeIdentifierHeartRate": {
        "key": "heart_rate",
        "category": "cardiovascular",
        "kind": "timeseries",
        "unit": "bpm",
        "source_unit": "count/min",
        "description": "Heart rate",
    },
    "HKQuantityTypeIdentifierOxygenSaturation": {
        "key": "oxygen_saturation",
        "category": "cardiovascular",
        "kind": "timeseries",
        "unit": "%",
        "source_unit": "%",
        "description": "Blood oxygen saturation",
    },
    "HKQuantityTypeIdentifierRespiratoryRate": {
        "key": "respiratory_rate",
        "category": "respiratory",
        "kind": "timeseries",
        "unit": "breaths/min",
        "source_unit": "count/min",
        "description": "Respiratory rate",
    },
    "HKQuantityTypeIdentifierBodyMass": {
        "key": "body_mass",
        "category": "body",
        "kind": "point",
        "unit": "kg",
        "source_unit": "kg",
        "description": "Body mass",
    },
    "HKQuantityTypeIdentifierHeight": {
        "key": "height",
        "category": "body",
        "kind": "point",
        "unit": "cm",
        "source_unit": "cm",
        "description": "Height",
    },
    "HKQuantityTypeIdentifierBodyMassIndex": {
        "key": "bmi",
        "category": "body",
        "kind": "point",
        "unit": "count",
        "source_unit": "count",
        "description": "Body mass index",
    },
}


def local_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def child_text(element: ET.Element, name: str) -> str | None:
    """
    Find the first element with the requested local name anywhere below
    the observation.

    CDA exports are namespace-qualified and may vary slightly in nesting
    between export versions, so descendant lookup is safer than assuming
    a fixed direct-child layout.
    """
    for child in element.iter():
        if local_name(child.tag) == name:
            if child.text:
                return child.text.strip()
            return None
    return None


def descendant(element: ET.Element, name: str) -> ET.Element | None:
    for child in element.iter():
        if local_name(child.tag) == name:
            return child
    return None


def parse_cda_timestamp(value: str | None) -> datetime | None:
    if not value:
        return None

    formats = (
        "%Y%m%d%H%M%S%z",
        "%Y%m%d%H%M%z",
        "%Y%m%d%H%M%S",
        "%Y%m%d%H%M",
        "%Y%m%d",
    )

    for fmt in formats:
        try:
            return datetime.strptime(value, fmt)
        except ValueError:
            continue

    return None


def normalize_value(type_name: str, value: float, unit: str | None) -> tuple[float, str]:
    """
    Normalize values to the canonical units defined in SUPPORTED_TYPES.
    """
    config = SUPPORTED_TYPES[type_name]

    if type_name == "HKQuantityTypeIdentifierOxygenSaturation":
        # HealthKit CDA exports examples such as:
        #   unit="%", value="0.98"
        # Normalize fraction to percentage.
        if 0.0 <= value <= 1.0:
            return value * 100.0, "%"
        return value, "%"

    if type_name == "HKQuantityTypeIdentifierHeartRate":
        return value, "bpm"

    if type_name == "HKQuantityTypeIdentifierRespiratoryRate":
        return value, "breaths/min"

    return value, config["unit"]


def percentile(values: list[float], p: float) -> float | None:
    if not values:
        return None
    if len(values) == 1:
        return values[0]

    ordered = sorted(values)
    position = (len(ordered) - 1) * p
    lower = math.floor(position)
    upper = math.ceil(position)

    if lower == upper:
        return ordered[lower]

    fraction = position - lower
    return ordered[lower] + (ordered[upper] - ordered[lower]) * fraction


def safe_round(value: float | None, digits: int = 2) -> float | None:
    if value is None:
        return None
    return round(value, digits)


def linear_slope(points: list[tuple[date, float]]) -> float | None:
    """
    Ordinary least-squares slope per day.
    Returns None when fewer than 2 distinct points exist.
    """
    if len(points) < 2:
        return None

    x0 = points[0][0]
    xs = [(d - x0).days for d, _ in points]
    ys = [v for _, v in points]

    mean_x = statistics.mean(xs)
    mean_y = statistics.mean(ys)

    denominator = sum((x - mean_x) ** 2 for x in xs)
    if denominator == 0:
        return None

    numerator = sum(
        (x - mean_x) * (y - mean_y)
        for x, y in zip(xs, ys)
    )

    return numerator / denominator


def trend_direction(slope: float | None, tolerance: float) -> str | None:
    if slope is None:
        return None
    if slope > tolerance:
        return "increasing"
    if slope < -tolerance:
        return "decreasing"
    return "stable"


def stats(values: list[float]) -> dict[str, Any]:
    if not values:
        return {
            "count": 0,
            "mean": None,
            "median": None,
            "min": None,
            "max": None,
            "stddev": None,
            "p10": None,
            "p25": None,
            "p75": None,
            "p90": None,
        }

    return {
        "count": len(values),
        "mean": safe_round(statistics.mean(values)),
        "median": safe_round(statistics.median(values)),
        "min": safe_round(min(values)),
        "max": safe_round(max(values)),
        "stddev": safe_round(statistics.stdev(values)) if len(values) >= 2 else 0.0,
        "p10": safe_round(percentile(values, 0.10)),
        "p25": safe_round(percentile(values, 0.25)),
        "p75": safe_round(percentile(values, 0.75)),
        "p90": safe_round(percentile(values, 0.90)),
    }


def median_absolute_deviation(values: list[float]) -> float | None:
    if not values:
        return None

    med = statistics.median(values)
    deviations = [abs(v - med) for v in values]
    return statistics.median(deviations)


def robust_z_score(value: float | None, values: list[float]) -> float | None:
    if value is None or len(values) < 2:
        return None

    med = statistics.median(values)
    mad = median_absolute_deviation(values)

    if mad is None or mad == 0:
        return None

    # 0.6745 converts MAD to the normal-distribution scale.
    return safe_round(0.6745 * (value - med) / mad)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Analyze Apple Health export_cda.xml and create AI-oriented health statistics."
    )

    parser.add_argument(
        "xml",
        type=Path,
        help="Path to export_cda.xml",
    )

    parser.add_argument(
        "--output",
        type=Path,
        default=Path("./health_analysis"),
        help="Output directory. Default: ./health_analysis",
    )

    return parser.parse_args()


def parse_observations(
    xml_path: Path,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """
    Parse the CDA document.

    ElementTree loads this CDA into memory. With the observed ~218k
    observations this is acceptable and keeps the parser simple/reliable.
    """
    tree = ET.parse(xml_path)
    root = tree.getroot()

    records: list[dict[str, Any]] = []

    total_observations = 0
    unsupported_types = Counter()
    sources = Counter()
    duplicates_removed = 0

    missing_type = 0
    missing_value = 0
    invalid_value = 0
    missing_timestamp = 0

    seen: set[tuple[Any, ...]] = set()

    for observation in root.iter():
        if local_name(observation.tag) != "observation":
            continue

        total_observations += 1

        type_name = child_text(observation, "type")

        if not type_name:
            missing_type += 1
            continue

        type_name = type_name.strip()

        if type_name not in SUPPORTED_TYPES:
            unsupported_types[type_name] += 1
            continue

        source_name = child_text(observation, "sourceName") or "UNKNOWN"

        # Find the measurement <value> that has a value attribute.
        value_element = None

        for element in observation.iter():
            if local_name(element.tag) != "value":
                continue

            if "value" in element.attrib:
                value_element = element
                break

        if value_element is None:
            missing_value += 1
            continue

        raw_value = value_element.attrib.get("value")
        source_unit = value_element.attrib.get("unit")

        if raw_value is None:
            continue

        try:
            numeric_value = float(raw_value)
        except (TypeError, ValueError):
            invalid_value += 1
            continue

        effective_time = descendant(observation, "effectiveTime")

        start_raw = None
        end_raw = None

        if effective_time is not None:
            for child in effective_time.iter():
                name = local_name(child.tag)
                if name == "low" and child.attrib.get("value"):
                    start_raw = child.attrib.get("value")
                elif name == "high" and child.attrib.get("value"):
                    end_raw = child.attrib.get("value")

        timestamp = parse_cda_timestamp(start_raw or end_raw)

        if timestamp is None:
            missing_timestamp += 1
            continue

        normalized_value, normalized_unit = normalize_value(
            type_name,
            numeric_value,
            source_unit,
        )

        # Source is deliberately excluded from deduplication.
        fingerprint = (
            type_name,
            timestamp.isoformat(),
            normalized_value,
            normalized_unit,
        )

        if fingerprint in seen:
            duplicates_removed += 1
            continue

        seen.add(fingerprint)
        sources[source_name] += 1

        records.append(
            {
                "type": type_name,
                "key": SUPPORTED_TYPES[type_name]["key"],
                "category": SUPPORTED_TYPES[type_name]["category"],
                "kind": SUPPORTED_TYPES[type_name]["kind"],
                "source": source_name,
                "timestamp": timestamp,
                "date": timestamp.date(),
                "value": normalized_value,
                "unit": normalized_unit,
            }
        )

    metadata = {
        "total_observations": total_observations,
        "supported_observations": len(records),
        "unsupported_observations": sum(unsupported_types.values()),
        "unsupported_types": dict(unsupported_types.most_common()),
        "duplicates_removed": duplicates_removed,
        "sources": dict(sources.most_common()),
        "parse_diagnostics": {
            "missing_type": missing_type,
            "missing_value": missing_value,
            "invalid_value": invalid_value,
            "missing_timestamp": missing_timestamp,
        },
    }

    records.sort(key=lambda r: r["timestamp"])

    return records, metadata


def group_daily(
    records: list[dict[str, Any]],
) -> dict[str, dict[date, list[float]]]:
    grouped: dict[str, dict[date, list[float]]] = defaultdict(
        lambda: defaultdict(list)
    )

    for record in records:
        grouped[record["key"]][record["date"]].append(record["value"])

    return grouped


def group_weekly(
    daily_values: dict[str, dict[date, float]],
) -> dict[str, dict[str, list[float]]]:
    grouped: dict[str, dict[str, list[float]]] = defaultdict(
        lambda: defaultdict(list)
    )

    for key, by_date in daily_values.items():
        for d, value in by_date.items():
            iso = d.isocalendar()
            week_key = f"{iso.year}-W{iso.week:02d}"
            grouped[key][week_key].append(value)

    return grouped


def group_monthly(
    daily_values: dict[str, dict[date, float]],
) -> dict[str, dict[str, list[float]]]:
    grouped: dict[str, dict[str, list[float]]] = defaultdict(
        lambda: defaultdict(list)
    )

    for key, by_date in daily_values.items():
        for d, value in by_date.items():
            month_key = f"{d.year:04d}-{d.month:02d}"
            grouped[key][month_key].append(value)

    return grouped


def daily_representative(
    records: list[dict[str, Any]],
) -> tuple[
    dict[str, dict[date, float]],
    dict[str, dict[date, dict[str, Any]]],
]:
    """
    Produce one representative value per metric/day.

    For time series metrics:
        median of the day's samples.

    For point metrics:
        median of measurements that day.

    In both cases the raw samples remain available in
    normalized_measurements.csv.
    """
    grouped = group_daily(records)

    representatives: dict[str, dict[date, float]] = defaultdict(dict)
    daily_details: dict[str, dict[date, dict[str, Any]]] = defaultdict(dict)

    for key, by_date in grouped.items():
        for d, values in by_date.items():
            value = statistics.median(values)

            representatives[key][d] = value

            daily_details[key][d] = {
                "date": d,
                "value": value,
                "sample_count": len(values),
            }

    return representatives, daily_details


def latest_record(records: list[dict[str, Any]]) -> dict[str, Any] | None:
    if not records:
        return None

    return max(records, key=lambda r: r["timestamp"])


def metric_records(
    records: list[dict[str, Any]],
) -> dict[str, list[dict[str, Any]]]:
    result: dict[str, list[dict[str, Any]]] = defaultdict(list)

    for record in records:
        result[record["key"]].append(record)

    return result


def filter_window(
    by_date: dict[date, float],
    start: date,
    end: date,
) -> list[float]:
    return [
        value
        for d, value in by_date.items()
        if start <= d <= end
    ]


def window_daily_points(
    by_date: dict[date, float],
    start: date,
    end: date,
) -> list[tuple[date, float]]:
    return sorted(
        [
            (d, value)
            for d, value in by_date.items()
            if start <= d <= end
        ],
        key=lambda item: item[0],
    )


def coverage_info(
    by_date: dict[date, float],
    dataset_start: date,
    dataset_end: date,
) -> dict[str, Any]:
    observed_days = len(by_date)

    if dataset_end < dataset_start:
        total_days = 0
    else:
        total_days = (dataset_end - dataset_start).days + 1

    coverage_ratio = (
        observed_days / total_days
        if total_days > 0
        else None
    )

    dates = sorted(by_date)

    longest_gap_days = 0

    if len(dates) >= 2:
        for previous, current in zip(dates, dates[1:]):
            gap = (current - previous).days - 1
            longest_gap_days = max(longest_gap_days, gap)

    return {
        "observed_days": observed_days,
        "period_days": total_days,
        "coverage_ratio": safe_round(coverage_ratio, 4),
        "longest_gap_days": longest_gap_days,
    }


def build_metric_summary(
    key: str,
    records: list[dict[str, Any]],
    by_date: dict[date, float],
    dataset_start: date,
    dataset_end: date,
) -> dict[str, Any]:
    config = next(
        value
        for value in SUPPORTED_TYPES.values()
        if value["key"] == key
    )

    records = sorted(records, key=lambda r: r["timestamp"])

    first = records[0]
    latest = records[-1]

    latest_day = latest["date"]
    latest_day_value = by_date.get(latest_day)

    recent_30_start = dataset_end - timedelta(days=29)
    recent_90_start = dataset_end - timedelta(days=89)
    recent_365_start = dataset_end - timedelta(days=364)

    # Baseline:
    # 365 days immediately before the latest 30-day period.
    baseline_end = recent_30_start - timedelta(days=1)
    baseline_start = baseline_end - timedelta(days=364)

    recent_30 = filter_window(
        by_date,
        recent_30_start,
        dataset_end,
    )

    recent_90 = filter_window(
        by_date,
        recent_90_start,
        dataset_end,
    )

    recent_365 = filter_window(
        by_date,
        recent_365_start,
        dataset_end,
    )

    baseline = filter_window(
        by_date,
        baseline_start,
        baseline_end,
    )

    current_value = latest["value"]

    if config["kind"] == "timeseries":
        current_value = latest_day_value

    baseline_median = (
        statistics.median(baseline)
        if baseline
        else None
    )

    absolute_change = None
    percent_change = None

    if current_value is not None and baseline_median is not None:
        absolute_change = current_value - baseline_median

        if baseline_median != 0:
            percent_change = (
                absolute_change / baseline_median
            ) * 100.0

    # Robust z-score against the baseline.
    current_z = robust_z_score(
        current_value,
        baseline,
    )

    # Long-term trend is calculated from daily representative values.
    trend_points = sorted(by_date.items())

    slope_per_day = linear_slope(trend_points)

    slope_per_month = (
        slope_per_day * 30.4375
        if slope_per_day is not None
        else None
    )

    # Tolerance avoids calling tiny numerical drift a trend.
    tolerance = 0.01

    direction = trend_direction(
        slope_per_month,
        tolerance,
    )

    sources = Counter(
        record["source"]
        for record in records
    )

    return {
        "description": config["description"],
        "unit": config["unit"],
        "kind": config["kind"],
        "data_coverage": {
            "first_measurement": first["timestamp"].isoformat(),
            "last_measurement": latest["timestamp"].isoformat(),
            **coverage_info(
                by_date,
                dataset_start,
                dataset_end,
            ),
        },
        "current": {
            "value": safe_round(current_value),
            "unit": config["unit"],
            "measurement_at": latest["timestamp"].isoformat(),
            "latest_day_median": (
                safe_round(latest_day_value)
                if latest_day_value is not None
                else None
            ),
        },
        "baseline": {
            "period": {
                "from": baseline_start.isoformat(),
                "to": baseline_end.isoformat(),
            },
            "statistics": stats(baseline),
        },
        "recent": {
            "30d": {
                "period": {
                    "from": recent_30_start.isoformat(),
                    "to": dataset_end.isoformat(),
                },
                "statistics": stats(recent_30),
            },
            "90d": {
                "period": {
                    "from": recent_90_start.isoformat(),
                    "to": dataset_end.isoformat(),
                },
                "statistics": stats(recent_90),
            },
            "365d": {
                "period": {
                    "from": recent_365_start.isoformat(),
                    "to": dataset_end.isoformat(),
                },
                "statistics": stats(recent_365),
            },
        },
        "current_vs_baseline": {
            "absolute_change": safe_round(absolute_change),
            "percent_change": safe_round(percent_change),
            "robust_z_score": current_z,
        },
        "long_term_trend": {
            "method": "linear_regression_on_daily_representative_values",
            "slope_per_day": safe_round(slope_per_day, 4),
            "slope_per_month": safe_round(slope_per_month, 4),
            "direction": direction,
            "observed_days": len(trend_points),
        },
        "sources": [
            {
                "name": source,
                "samples": count,
            }
            for source, count in sources.most_common()
        ],
    }


def write_csv(
    path: Path,
    rows: list[dict[str, Any]],
    fieldnames: list[str],
) -> None:
    with path.open(
        "w",
        newline="",
        encoding="utf-8-sig",
    ) as file:
        writer = csv.DictWriter(
            file,
            fieldnames=fieldnames,
            extrasaction="ignore",
        )

        writer.writeheader()

        for row in rows:
            writer.writerow(row)


def build_daily_rows(
    daily_details: dict[str, dict[date, dict[str, Any]]],
) -> list[dict[str, Any]]:
    rows = []

    for key, by_date in daily_details.items():
        config = next(
            value
            for value in SUPPORTED_TYPES.values()
            if value["key"] == key
        )

        for d, detail in sorted(by_date.items()):
            rows.append(
                {
                    "date": d.isoformat(),
                    "metric": key,
                    "value": safe_round(detail["value"]),
                    "unit": config["unit"],
                    "sample_count": detail["sample_count"],
                }
            )

    return rows


def build_period_rows(
    daily_values: dict[str, dict[date, float]],
    period: str,
) -> list[dict[str, Any]]:
    if period == "weekly":
        grouped = group_weekly(daily_values)
    elif period == "monthly":
        grouped = group_monthly(daily_values)
    else:
        raise ValueError(period)

    rows = []

    for key, periods in grouped.items():
        config = next(
            value
            for value in SUPPORTED_TYPES.values()
            if value["key"] == key
        )

        for period_key, values in sorted(periods.items()):
            summary = stats(values)

            rows.append(
                {
                    "period": period_key,
                    "metric": key,
                    "unit": config["unit"],
                    "count_of_daily_values": len(values),
                    "mean": summary["mean"],
                    "median": summary["median"],
                    "min": summary["min"],
                    "max": summary["max"],
                    "stddev": summary["stddev"],
                    "p10": summary["p10"],
                    "p25": summary["p25"],
                    "p75": summary["p75"],
                    "p90": summary["p90"],
                }
            )

    return rows


def build_normalized_rows(
    records: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    return [
        {
            "timestamp": record["timestamp"].isoformat(),
            "date": record["date"].isoformat(),
            "metric": record["key"],
            "healthkit_type": record["type"],
            "category": record["category"],
            "source": record["source"],
            "value": safe_round(record["value"], 6),
            "unit": record["unit"],
        }
        for record in records
    ]


def json_safe(value: Any) -> Any:
    if isinstance(value, dict):
        return {
            str(k): json_safe(v)
            for k, v in value.items()
        }

    if isinstance(value, list):
        return [json_safe(v) for v in value]

    if isinstance(value, (datetime, date)):
        return value.isoformat()

    return value


def build_ai_health(
    records: list[dict[str, Any]],
    metadata: dict[str, Any],
    daily_values: dict[str, dict[date, float]],
) -> dict[str, Any]:
    if not records:
        raise RuntimeError(
            "No supported measurements were found."
        )

    dataset_start = min(
        record["date"]
        for record in records
    )

    dataset_end = max(
        record["date"]
        for record in records
    )

    records_by_key = metric_records(records)

    metric_summaries = {}

    for type_name, config in SUPPORTED_TYPES.items():
        key = config["key"]

        if key not in records_by_key:
            continue

        metric_summaries[key] = build_metric_summary(
            key=key,
            records=records_by_key[key],
            by_date=daily_values[key],
            dataset_start=dataset_start,
            dataset_end=dataset_end,
        )

    # Group by semantic category for AI readability.
    categorized = {
        "cardiovascular": {},
        "respiratory": {},
        "body": {},
    }

    for key, summary in metric_summaries.items():
        config = next(
            value
            for value in SUPPORTED_TYPES.values()
            if value["key"] == key
        )

        categorized[config["category"]][key] = summary

    return json_safe(
        {
            "schema_version": "1.0",
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "purpose": (
                "Compact longitudinal statistics derived from Apple Health "
                "CDA export for AI-assisted personal health interpretation."
            ),
            "scope": {
                "data_format": "Apple Health HL7 CDA export",
                "period": {
                    "from": dataset_start.isoformat(),
                    "to": dataset_end.isoformat(),
                },
                "supported_metrics": list(metric_summaries.keys()),
            },
            "interpretation_notes": [
                "This dataset contains only metrics actually present in the CDA export.",
                "Heart rate, oxygen saturation, and respiratory rate are summarized from daily representative values.",
                "Body mass, height, and BMI are point-in-time measurements.",
                "Oxygen saturation values such as 0.98 are normalized to 98.0%.",
                "Exact duplicate measurements are removed using type, timestamp, value, and normalized unit.",
                "Source names are retained because the export contains multiple Apple Watch and body-composition sources.",
                "No resting heart rate, HRV, VO2 max, sleep, steps, or workout metrics are inferred when they are absent from the export.",
                "This is a statistical summary and does not constitute a medical diagnosis.",
            ],
            "data_quality": {
                "total_observations_in_cda": metadata["total_observations"],
                "supported_observations": metadata["supported_observations"],
                "unsupported_observations": metadata["unsupported_observations"],
                "duplicates_removed": metadata["duplicates_removed"],
                "sources": metadata["sources"],
                "unsupported_types": metadata["unsupported_types"],
            },
            "metrics": categorized,
        }
    )


def main() -> int:
    args = parse_args()

    xml_path = args.xml.resolve()
    output_dir = args.output.resolve()

    if not xml_path.exists():
        print(
            f"ERROR: XML file does not exist: {xml_path}",
            file=sys.stderr,
        )
        return 1

    output_dir.mkdir(
        parents=True,
        exist_ok=True,
    )

    print(f"Parsing: {xml_path}")

    records, metadata = parse_observations(xml_path)

    if not records:
        print(
            "ERROR: No supported observations found.",
            file=sys.stderr,
        )
        print()
        print("Parse diagnostics:")
        print(f"  total observations: {metadata['total_observations']:,}")
        print(f"  unsupported observations: {metadata['unsupported_observations']:,}")
        print(f"  missing type: {metadata['parse_diagnostics']['missing_type']:,}")
        print(f"  missing value: {metadata['parse_diagnostics']['missing_value']:,}")
        print(f"  invalid value: {metadata['parse_diagnostics']['invalid_value']:,}")
        print(f"  missing timestamp: {metadata['parse_diagnostics']['missing_timestamp']:,}")
        print()
        print("Unsupported types:")
        for type_name, count in list(metadata["unsupported_types"].items())[:20]:
            print(f"  {count:,}  {type_name}")
        return 1

    daily_values, daily_details = daily_representative(records)

    daily_rows = build_daily_rows(daily_details)
    weekly_rows = build_period_rows(
        daily_values,
        "weekly",
    )
    monthly_rows = build_period_rows(
        daily_values,
        "monthly",
    )
    normalized_rows = build_normalized_rows(records)

    ai_health = build_ai_health(
        records,
        metadata,
        daily_values,
    )

    write_csv(
        output_dir / "daily_metrics.csv",
        daily_rows,
        [
            "date",
            "metric",
            "value",
            "unit",
            "sample_count",
        ],
    )

    write_csv(
        output_dir / "weekly_metrics.csv",
        weekly_rows,
        [
            "period",
            "metric",
            "unit",
            "count_of_daily_values",
            "mean",
            "median",
            "min",
            "max",
            "stddev",
            "p10",
            "p25",
            "p75",
            "p90",
        ],
    )

    write_csv(
        output_dir / "monthly_metrics.csv",
        monthly_rows,
        [
            "period",
            "metric",
            "unit",
            "count_of_daily_values",
            "mean",
            "median",
            "min",
            "max",
            "stddev",
            "p10",
            "p25",
            "p75",
            "p90",
        ],
    )

    write_csv(
        output_dir / "normalized_measurements.csv",
        normalized_rows,
        [
            "timestamp",
            "date",
            "metric",
            "healthkit_type",
            "category",
            "source",
            "value",
            "unit",
        ],
    )

    with (output_dir / "ai_health.json").open(
        "w",
        encoding="utf-8",
    ) as file:
        json.dump(
            ai_health,
            file,
            ensure_ascii=False,
            indent=2,
        )

    # ----------------------------------------------------------------
    # Console summary
    # ----------------------------------------------------------------

    print()
    print("=" * 80)
    print("APPLE HEALTH ANALYSIS")
    print("=" * 80)

    print(
        f"Total CDA observations: {metadata['total_observations']:,}"
    )

    print(
        f"Supported measurements: {metadata['supported_observations']:,}"
    )

    print(
        f"Duplicates removed:     {metadata['duplicates_removed']:,}"
    )

    print()

    for key, summary in ai_health["metrics"]["cardiovascular"].items():
        current = summary["current"]["value"]
        unit = summary["unit"]

        print(
            f"{key:25s} current={current} {unit}"
        )

    for key, summary in ai_health["metrics"]["respiratory"].items():
        current = summary["current"]["value"]
        unit = summary["unit"]

        print(
            f"{key:25s} current={current} {unit}"
        )

    for key, summary in ai_health["metrics"]["body"].items():
        current = summary["current"]["value"]
        unit = summary["unit"]

        print(
            f"{key:25s} current={current} {unit}"
        )

    print()
    print(f"Output directory: {output_dir}")
    print()
    print("Generated:")
    print(f"  {output_dir / 'ai_health.json'}")
    print(f"  {output_dir / 'daily_metrics.csv'}")
    print(f"  {output_dir / 'weekly_metrics.csv'}")
    print(f"  {output_dir / 'monthly_metrics.csv'}")
    print(f"  {output_dir / 'normalized_measurements.csv'}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
