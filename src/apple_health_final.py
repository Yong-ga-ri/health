import argparse
import csv
import json
import math
import os
import statistics
import xml.etree.ElementTree as ET

from collections import Counter, defaultdict
from datetime import datetime, timedelta, date


# ============================================================
# Configuration
# ============================================================

APPLE_WATCH_SOURCES = {
    "용길한의 Apple Watch",
    "용길한’s Apple Watch",
}

SOURCE_NORMALIZATION = {
    "용길한의 Apple Watch": "Apple Watch",
    "용길한’s Apple Watch": "Apple Watch",
}

BODY_SOURCES = {
    "OKOK",
    "OKOK·국제판",
    "InBody",
    "건강",
    "Hevy",
}


TARGETS = {
    # Activity
    "steps": {
        "type": "HKQuantityTypeIdentifierStepCount",
        "name": "Steps",
        "unit": "count",
        "aggregation": "sum",
    },
    "walking_running_distance": {
        "type": "HKQuantityTypeIdentifierDistanceWalkingRunning",
        "name": "Walking/Running Distance",
        "unit": "km",
        "aggregation": "sum",
    },
    "cycling_distance": {
        "type": "HKQuantityTypeIdentifierDistanceCycling",
        "name": "Cycling Distance",
        "unit": "km",
        "aggregation": "sum",
    },
    "active_energy": {
        "type": "HKQuantityTypeIdentifierActiveEnergyBurned",
        "name": "Active Energy",
        "unit": "kcal",
        "aggregation": "sum",
    },
    "basal_energy": {
        "type": "HKQuantityTypeIdentifierBasalEnergyBurned",
        "name": "Basal Energy",
        "unit": "kcal",
        "aggregation": "sum",
    },
    "exercise_time": {
        "type": "HKQuantityTypeIdentifierAppleExerciseTime",
        "name": "Exercise Time",
        "unit": "min",
        "aggregation": "sum",
    },
    "stand_time": {
        "type": "HKQuantityTypeIdentifierAppleStandTime",
        "name": "Stand Time",
        "unit": "min",
        "aggregation": "sum",
    },
    "flights_climbed": {
        "type": "HKQuantityTypeIdentifierFlightsClimbed",
        "name": "Flights Climbed",
        "unit": "count",
        "aggregation": "sum",
    },

    # Cardiovascular / respiratory
    "heart_rate": {
        "type": "HKQuantityTypeIdentifierHeartRate",
        "name": "Heart Rate",
        "unit": "count/min",
        "aggregation": "median",
    },
    "resting_heart_rate": {
        "type": "HKQuantityTypeIdentifierRestingHeartRate",
        "name": "Resting Heart Rate",
        "unit": "count/min",
        "aggregation": "latest",
    },
    "hrv": {
        "type": "HKQuantityTypeIdentifierHeartRateVariabilitySDNN",
        "name": "Heart Rate Variability (SDNN)",
        "unit": "ms",
        "aggregation": "median",
    },
    "walking_heart_rate": {
        "type": "HKQuantityTypeIdentifierWalkingHeartRateAverage",
        "name": "Walking Heart Rate",
        "unit": "count/min",
        "aggregation": "median",
    },
    "respiratory_rate": {
        "type": "HKQuantityTypeIdentifierRespiratoryRate",
        "name": "Respiratory Rate",
        "unit": "count/min",
        "aggregation": "median",
    },
    "oxygen_saturation": {
        "type": "HKQuantityTypeIdentifierOxygenSaturation",
        "name": "Oxygen Saturation",
        "unit": "%",
        "aggregation": "median",
    },
    "vo2_max": {
        "type": "HKQuantityTypeIdentifierVO2Max",
        "name": "VO2 Max",
        "unit": "mL/min/kg",
        "aggregation": "latest",
    },
    "heart_rate_recovery": {
        "type": "HKQuantityTypeIdentifierHeartRateRecoveryOneMinute",
        "name": "Heart Rate Recovery (1 min)",
        "unit": "count/min",
        "aggregation": "latest",
    },

    # Mobility / running
    "walking_speed": {
        "type": "HKQuantityTypeIdentifierWalkingSpeed",
        "name": "Walking Speed",
        "unit": "km/hr",
        "aggregation": "median",
    },
    "walking_step_length": {
        "type": "HKQuantityTypeIdentifierWalkingStepLength",
        "name": "Walking Step Length",
        "unit": "cm",
        "aggregation": "median",
    },
    "walking_double_support": {
        "type": "HKQuantityTypeIdentifierWalkingDoubleSupportPercentage",
        "name": "Walking Double Support",
        "unit": "%",
        "aggregation": "median",
    },
    "walking_asymmetry": {
        "type": "HKQuantityTypeIdentifierWalkingAsymmetryPercentage",
        "name": "Walking Asymmetry",
        "unit": "%",
        "aggregation": "median",
    },
    "running_speed": {
        "type": "HKQuantityTypeIdentifierRunningSpeed",
        "name": "Running Speed",
        "unit": "km/hr",
        "aggregation": "median",
    },
    "running_power": {
        "type": "HKQuantityTypeIdentifierRunningPower",
        "name": "Running Power",
        "unit": "W",
        "aggregation": "median",
    },
    "running_vertical_oscillation": {
        "type": "HKQuantityTypeIdentifierRunningVerticalOscillation",
        "name": "Running Vertical Oscillation",
        "unit": "cm",
        "aggregation": "median",
    },
    "running_ground_contact_time": {
        "type": "HKQuantityTypeIdentifierRunningGroundContactTime",
        "name": "Running Ground Contact Time",
        "unit": "ms",
        "aggregation": "median",
    },
    "running_stride_length": {
        "type": "HKQuantityTypeIdentifierRunningStrideLength",
        "name": "Running Stride Length",
        "unit": "m",
        "aggregation": "median",
    },

    # Environment / recovery
    "time_in_daylight": {
        "type": "HKQuantityTypeIdentifierTimeInDaylight",
        "name": "Time in Daylight",
        "unit": "min",
        "aggregation": "sum",
    },
    "environmental_audio_exposure": {
        "type": "HKQuantityTypeIdentifierEnvironmentalAudioExposure",
        "name": "Environmental Audio Exposure",
        "unit": "dBASPL",
        "aggregation": "median",
    },
    "headphone_audio_exposure": {
        "type": "HKQuantityTypeIdentifierHeadphoneAudioExposure",
        "name": "Headphone Audio Exposure",
        "unit": "dBASPL",
        "aggregation": "median",
    },
}


BODY_TARGETS = {
    "body_mass": {
        "type": "HKQuantityTypeIdentifierBodyMass",
        "name": "Body Mass",
        "unit": "kg",
    },
    "body_fat": {
        "type": "HKQuantityTypeIdentifierBodyFatPercentage",
        "name": "Body Fat",
        "unit": "%",
    },
    "lean_body_mass": {
        "type": "HKQuantityTypeIdentifierLeanBodyMass",
        "name": "Lean Body Mass",
        "unit": "kg",
    },
    "bmi": {
        "type": "HKQuantityTypeIdentifierBodyMassIndex",
        "name": "BMI",
        "unit": "count",
    },
}


SLEEP_TYPE = "HKCategoryTypeIdentifierSleepAnalysis"


# Workout is intentionally kept separate from daily canonical metrics.
# Workout statistics (e.g. Active Energy) must NOT be added to
# <Record>-based daily totals again, otherwise energy/distance can
# be double-counted.
WORKOUT_TYPES = {
    "HKWorkoutActivityTypeWalking": "Walking",
    "HKWorkoutActivityTypeRunning": "Running",
    "HKWorkoutActivityTypeCycling": "Cycling",
    "HKWorkoutActivityTypeTraditionalStrengthTraining": "Traditional Strength Training",
}


WORKOUT_STATISTICS = {
    "HKQuantityTypeIdentifierActiveEnergyBurned": ("Active Energy", "kcal"),
    "HKQuantityTypeIdentifierBasalEnergyBurned": ("Basal Energy", "kcal"),
    "HKQuantityTypeIdentifierDistanceWalkingRunning": ("Walking/Running Distance", "km"),
    "HKQuantityTypeIdentifierDistanceCycling": ("Cycling Distance", "km"),
    "HKQuantityTypeIdentifierHeartRate": ("Heart Rate", "count/min"),
}


# ============================================================
# Utilities
# ============================================================

def parse_datetime(value):
    return datetime.strptime(value, "%Y-%m-%d %H:%M:%S %z")


def local_date(dt):
    return dt.date()


def normalize_source(source):
    normalized = " ".join(source.split())
    return SOURCE_NORMALIZATION.get(normalized, normalized)


def normalize_number(value):
    return float(value)


def percentile(values, p):
    if not values:
        return None

    values = sorted(values)

    if len(values) == 1:
        return values[0]

    index = (len(values) - 1) * p / 100
    lower = math.floor(index)
    upper = math.ceil(index)

    if lower == upper:
        return values[lower]

    weight = index - lower
    return values[lower] * (1 - weight) + values[upper] * weight


def summarize(values):
    if not values:
        return None

    return {
        "count": len(values),
        "mean": statistics.mean(values),
        "median": statistics.median(values),
        "min": min(values),
        "max": max(values),
        "stddev": statistics.stdev(values) if len(values) >= 2 else 0.0,
        "p10": percentile(values, 10),
        "p25": percentile(values, 25),
        "p75": percentile(values, 75),
        "p90": percentile(values, 90),
    }


def safe_change(current, previous):
    if current is None or previous is None:
        return None
    return current - previous


def safe_change_percent(current, previous):
    if current is None or previous is None or previous == 0:
        return None
    return (current - previous) / abs(previous) * 100


def linear_slope(values):
    if len(values) < 2:
        return None

    n = len(values)
    x_mean = sum(range(n)) / n
    y_mean = statistics.mean(values)

    numerator = sum(
        (x - x_mean) * (y - y_mean)
        for x, y in enumerate(values)
    )
    denominator = sum((x - x_mean) ** 2 for x in range(n))

    if denominator == 0:
        return None

    return numerator / denominator


def trend_direction(slope):
    if slope is None:
        return "insufficient_data"
    if slope > 0:
        return "increasing"
    if slope < 0:
        return "decreasing"
    return "stable"


def to_date(value):
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    return datetime.fromisoformat(str(value)).date()


def write_json(path, data):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2, allow_nan=False)


def write_jsonl(path, rows):
    with open(path, "w", encoding="utf-8") as f:
        for row in rows:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")


def write_csv(path, fieldnames, rows):
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)


# ============================================================
# Sleep
# ============================================================

def merge_intervals(intervals):
    if not intervals:
        return []

    intervals = sorted(intervals, key=lambda x: x[0])
    merged = [intervals[0]]

    for start, end in intervals[1:]:
        last_start, last_end = merged[-1]

        if start <= last_end:
            merged[-1] = (last_start, max(last_end, end))
        else:
            merged.append((start, end))

    return merged


def build_sleep_nights(intervals):
    in_bed = [
        (start, end)
        for start, end, value in intervals
        if value == "HKCategoryValueSleepAnalysisInBed"
    ]

    selected = in_bed if in_bed else [
        (start, end) for start, end, _ in intervals
    ]

    merged = merge_intervals(selected)
    nights = []

    for start, end in merged:
        duration_hours = (end - start).total_seconds() / 3600

        if duration_hours <= 0:
            continue

        nights.append({
            "date": end.date().isoformat(),
            "start": start.isoformat(),
            "end": end.isoformat(),
            "duration_hours": duration_hours,
        })

    return nights


# ============================================================
# Workout parser
# ============================================================

def parse_workout(elem):
    activity_type = elem.attrib.get("workoutActivityType", "")
    activity_name = WORKOUT_TYPES.get(activity_type, activity_type)

    # Unlike quantity records, Workout is an event dataset.
    # Do not whitelist/filter by source here: Apple Health can export
    # workouts from Apple Watch, iPhone, or third-party apps, and source
    # naming can vary by device/app/version. Preserve the workout and its
    # source so downstream consumers can filter explicitly if needed.
    source = normalize_source(elem.attrib.get("sourceName", ""))

    try:
        start = parse_datetime(elem.attrib["startDate"])
        end = parse_datetime(elem.attrib["endDate"])
    except (KeyError, ValueError):
        return None

    duration = elem.attrib.get("duration")
    try:
        duration_value = float(duration) if duration is not None else None
    except ValueError:
        duration_value = None

    duration_unit = elem.attrib.get("durationUnit", "min")
    if duration_value is not None and duration_unit == "s":
        duration_min = duration_value / 60
    elif duration_value is not None and duration_unit == "hr":
        duration_min = duration_value * 60
    else:
        duration_min = duration_value

    statistics = {}

    for stat in elem.findall("WorkoutStatistics"):
        stat_type = stat.attrib.get("type")
        config = WORKOUT_STATISTICS.get(stat_type)

        if config is None:
            continue

        name, unit = config

        value = stat.attrib.get("sum")
        if value is None:
            # Some workout statistics can be average/min/max only.
            value = stat.attrib.get("average")

        if value is None:
            continue

        try:
            numeric = float(value)
        except ValueError:
            continue

        statistics[name] = {
            "name": name,
            "unit": unit,
            "value": numeric,
        }

    metadata = {}
    for item in elem.findall("MetadataEntry"):
        key = item.attrib.get("key")
        value = item.attrib.get("value")

        if key:
            metadata[key] = value

    return {
        "activity_type": activity_type,
        "activity_name": activity_name,
        "start": start.isoformat(),
        "end": end.isoformat(),
        "date": start.date().isoformat(),
        "duration_min": duration_min,
        "source": source,
        "source_version": elem.attrib.get("sourceVersion"),
        "device": elem.attrib.get("device"),
        "statistics": statistics,
        "metadata": metadata,
    }


def build_workout_summary(workouts):
    by_type = defaultdict(list)
    by_date = defaultdict(list)

    for workout in workouts:
        by_type[workout["activity_name"]].append(workout)
        by_date[workout["date"]].append(workout)

    type_summary = {}

    for activity_name, items in sorted(by_type.items()):
        durations = [
            x["duration_min"]
            for x in items
            if x.get("duration_min") is not None
        ]

        type_summary[activity_name] = {
            "count": len(items),
            "duration_min_total": sum(durations),
            "duration_min_summary": summarize(durations),
            "first_date": min(x["date"] for x in items),
            "last_date": max(x["date"] for x in items),
        }

    daily = {}

    for day, items in sorted(by_date.items()):
        activities = Counter(x["activity_name"] for x in items)

        duration_total = sum(
            x["duration_min"]
            for x in items
            if x.get("duration_min") is not None
        )

        daily[day] = {
            "workout_count": len(items),
            "duration_min_total": duration_total,
            "activity_counts": dict(sorted(activities.items())),
        }

    return {
        "total_workouts": len(workouts),
        "by_activity": type_summary,
        "daily": daily,
    }


# ============================================================
# Main streaming parser
# ============================================================

def parse_export(input_file):
    daily_raw = defaultdict(lambda: defaultdict(list))
    body_raw = defaultdict(lambda: defaultdict(list))
    sleep_intervals = []
    workouts = []

    record_count = 0
    target_count = 0
    workout_count = 0

    target_types = {
        config["type"]: key
        for key, config in TARGETS.items()
    }

    body_types = {
        config["type"]: key
        for key, config in BODY_TARGETS.items()
    }

    print(f"Reading: {input_file}")

    # Important:
    # - We stream the XML so the 1.4M-record file does not need
    #   to be loaded into memory.
    # - We clear Record/Workout only after their full element
    #   has been processed.
    # - WorkoutStatistics/MetadataEntry must NOT be cleared before
    #   the parent Workout is processed.
    context = ET.iterparse(input_file, events=("end",))

    for _, elem in context:
        tag = elem.tag

        # ----------------------------------------------------
        # Quantity / category Record
        # ----------------------------------------------------
        if tag == "Record":
            record_count += 1

            record_type = elem.attrib.get("type")
            source = elem.attrib.get("sourceName", "")
            normalized_source = normalize_source(source)

            # Canonical Apple Watch measurements
            if (
                record_type in target_types
                and normalized_source == "Apple Watch"
            ):
                metric = target_types[record_type]

                try:
                    dt = parse_datetime(elem.attrib["endDate"])
                    value = normalize_number(elem.attrib["value"])

                    if metric == "oxygen_saturation" and value <= 1:
                        value *= 100

                    day = local_date(dt)
                    daily_raw[metric][day].append(value)
                    target_count += 1

                except (KeyError, ValueError):
                    pass

            # Body composition
            elif (
                record_type in body_types
                and source in BODY_SOURCES
            ):
                metric = body_types[record_type]

                try:
                    dt = parse_datetime(elem.attrib["endDate"])
                    value = normalize_number(elem.attrib["value"])

                    if metric == "body_fat" and value <= 1:
                        value *= 100

                    day = local_date(dt)

                    body_raw[metric][day].append({
                        "datetime": dt,
                        "value": value,
                        "source": source,
                    })

                except (KeyError, ValueError):
                    pass

            # Sleep
            elif (
                record_type == SLEEP_TYPE
                and normalized_source == "Apple Watch"
            ):
                try:
                    start = parse_datetime(elem.attrib["startDate"])
                    end = parse_datetime(elem.attrib["endDate"])
                    value = elem.attrib.get("value", "")

                    sleep_intervals.append((start, end, value))

                except (KeyError, ValueError):
                    pass

            # Clear only after the Record is fully handled.
            elem.clear()

            if record_count % 200_000 == 0:
                print(f"  processed records: {record_count:,}")

        # ----------------------------------------------------
        # Workout
        # ----------------------------------------------------
        elif tag == "Workout":
            workout = parse_workout(elem)

            if workout is not None:
                workouts.append(workout)
                workout_count += 1

            # Workout is now fully processed, including its
            # WorkoutStatistics and MetadataEntry children.
            elem.clear()

    print()
    print(f"Total records: {record_count:,}")
    print(f"Canonical records: {target_count:,}")
    print(f"Workout count: {workout_count:,}")
    print(f"Sleep intervals: {len(sleep_intervals):,}")

    return daily_raw, body_raw, sleep_intervals, workouts


# ============================================================
# Daily aggregation
# ============================================================

def aggregate_daily(daily_raw):
    result = {}

    for metric, by_date in daily_raw.items():
        config = TARGETS[metric]
        result[metric] = {}

        for raw_date, values in sorted(by_date.items()):
            date_key = (
                raw_date.date().isoformat()
                if isinstance(raw_date, datetime)
                else raw_date.isoformat()
                if isinstance(raw_date, date)
                else str(raw_date)
            )

            aggregation = config["aggregation"]

            if aggregation == "sum":
                value = sum(values)
            elif aggregation == "median":
                value = statistics.median(values)
            elif aggregation == "latest":
                value = values[-1]
            else:
                raise ValueError(
                    f"Unknown aggregation: {aggregation}"
                )

            result[metric][date_key] = {
                "value": value,
                "count": len(values),
            }

    return result


# ============================================================
# Period aggregation
# ============================================================

def period_key(day, period):
    if period == "week":
        monday = day - timedelta(days=day.weekday())
        return monday.isoformat()

    if period == "month":
        return day.strftime("%Y-%m")

    return day.isoformat()


def build_period_rows(daily, period):
    buckets = defaultdict(lambda: defaultdict(list))

    for metric, by_date in daily.items():
        for date_str, item in by_date.items():
            day = to_date(date_str)
            key = period_key(day, period)
            buckets[key][metric].append(item["value"])

    rows = []

    for period_value in sorted(buckets):
        for metric in sorted(buckets[period_value]):
            values = buckets[period_value][metric]
            config = TARGETS[metric]
            stats = summarize(values)

            # For sum-type metrics, "total" is the meaningful period
            # quantity. For rate/point metrics, total is omitted.
            total = (
                sum(values)
                if config["aggregation"] == "sum"
                else None
            )

            rows.append({
                "period": period_value,
                "metric": metric,
                "name": config["name"],
                "unit": config["unit"],
                "aggregation": config["aggregation"],
                "total": total,
                **stats,
            })

    return rows


def add_period_changes(rows):
    previous = {}

    for row in rows:
        metric = row["metric"]

        # Compare totals for additive metrics, otherwise medians.
        current = (
            row["total"]
            if row["aggregation"] == "sum"
            else row["median"]
        )

        prev = previous.get(metric)

        row["previous_value"] = prev
        row["change"] = safe_change(current, prev)
        row["change_percent"] = safe_change_percent(current, prev)

        previous[metric] = current


# ============================================================
# Baseline / trends
# ============================================================

def build_baseline(daily):
    baseline = {}

    for metric, by_date in daily.items():
        values = [
            item["value"]
            for _, item in sorted(by_date.items())
        ]

        if not values:
            continue

        dates = sorted(by_date)

        baseline[metric] = {
            "name": TARGETS[metric]["name"],
            "unit": TARGETS[metric]["unit"],
            "aggregation": TARGETS[metric]["aggregation"],
            "period": {
                "start": dates[0],
                "end": dates[-1],
            },
            **summarize(values),
        }

    return baseline


def build_trends(daily):
    trends = {}

    for metric, by_date in daily.items():
        ordered = sorted(by_date.items())

        if len(ordered) < 2:
            trends[metric] = {
                "direction": "insufficient_data",
                "monthly_slope": None,
                "monthly_points": 0,
                "recent_365_days": None,
            }
            continue

        monthly = defaultdict(list)

        for date_str, item in ordered:
            monthly[date_str[:7]].append(item["value"])

        monthly_values = [
            statistics.median(monthly[month])
            for month in sorted(monthly)
        ]

        slope = linear_slope(monthly_values)

        last_date = to_date(ordered[-1][0])
        cutoff = last_date - timedelta(days=365)

        recent_values = [
            item["value"]
            for date_str, item in ordered
            if to_date(date_str) >= cutoff
        ]

        trends[metric] = {
            "direction": trend_direction(slope),
            "monthly_slope": slope,
            "monthly_points": len(monthly_values),
            "recent_365_days": summarize(recent_values),
        }

    return trends


# ============================================================
# AI-oriented summary
# ============================================================

def build_ai_health(
    daily,
    body_daily,
    sleep_nights,
    baseline,
    trends,
    workout_summary,
):
    result = {
        "schema_version": "3.0",
        "source": {
            "type": "Apple Health export",
            "canonical_activity_source": "Apple Watch",
            "generated_from": "내보내기.xml",
        },
        "metrics": {},
        "body_composition": {},
        "sleep": {},
        "workouts": workout_summary,
        "baseline": baseline,
        "trends": trends,
    }

    for metric, by_date in daily.items():
        dates = sorted(by_date)

        if not dates:
            continue

        latest_date = dates[-1]
        latest = by_date[latest_date]
        latest_day = to_date(latest_date)

        recent_30 = []
        recent_90 = []

        for date_str, item in by_date.items():
            delta = (latest_day - to_date(date_str)).days

            if 0 <= delta <= 30:
                recent_30.append(item["value"])

            if 0 <= delta <= 90:
                recent_90.append(item["value"])

        result["metrics"][metric] = {
            "name": TARGETS[metric]["name"],
            "unit": TARGETS[metric]["unit"],
            "aggregation": TARGETS[metric]["aggregation"],
            "latest": {
                "date": latest_date,
                "value": latest["value"],
            },
            "recent_30_days": summarize(recent_30),
            "recent_90_days": summarize(recent_90),
            "baseline": baseline.get(metric),
            "trend": trends.get(metric),
        }

    for metric, by_date in body_daily.items():
        dates = sorted(by_date)

        if not dates:
            continue

        latest_date = dates[-1]
        latest = by_date[latest_date]

        result["body_composition"][metric] = {
            "name": BODY_TARGETS[metric]["name"],
            "unit": BODY_TARGETS[metric]["unit"],
            "latest": {
                "date": latest_date,
                "value": latest["value"],
                "source": latest["source"],
            },
            "history": [
                {
                    "date": day,
                    "value": item["value"],
                    "source": item["source"],
                }
                for day, item in sorted(by_date.items())
            ],
        }

    if sleep_nights:
        durations = [x["duration_hours"] for x in sleep_nights]

        result["sleep"] = {
            "metric": "nightly_sleep_duration",
            "unit": "hours",
            "period": {
                "start": sleep_nights[0]["date"],
                "end": sleep_nights[-1]["date"],
            },
            "count": len(sleep_nights),
            "summary": summarize(durations),
            "latest": sleep_nights[-1],
            "note": (
                "Sleep data is primarily InBed records; "
                "detailed sleep-stage data may be sparse."
            ),
        }

    return result


# ============================================================
# Main
# ============================================================

def main(input_file, output_dir):
    os.makedirs(output_dir, exist_ok=True)

    (
        daily_raw,
        body_raw,
        sleep_intervals,
        workouts,
    ) = parse_export(input_file)

    daily = aggregate_daily(daily_raw)

    body_daily = {}

    for metric, by_date in body_raw.items():
        body_daily[metric] = {}

        for day, records in by_date.items():
            latest = max(records, key=lambda x: x["datetime"])

            body_daily[metric][day.isoformat()] = {
                "value": latest["value"],
                "source": latest["source"],
            }

    sleep_nights = build_sleep_nights(sleep_intervals)

    workout_summary = build_workout_summary(workouts)

    weekly_rows = build_period_rows(daily, "week")
    monthly_rows = build_period_rows(daily, "month")

    add_period_changes(weekly_rows)
    add_period_changes(monthly_rows)

    baseline = build_baseline(daily)
    trends = build_trends(daily)

    ai_health = build_ai_health(
        daily=daily,
        body_daily=body_daily,
        sleep_nights=sleep_nights,
        baseline=baseline,
        trends=trends,
        workout_summary=workout_summary,
    )

    # --------------------------------------------------------
    # Outputs
    # --------------------------------------------------------

    write_json(
        os.path.join(output_dir, "daily.json"),
        daily,
    )

    write_jsonl(
        os.path.join(output_dir, "workouts.jsonl"),
        workouts,
    )

    write_json(
        os.path.join(output_dir, "workout_summary.json"),
        workout_summary,
    )

    fields = [
        "period",
        "metric",
        "name",
        "unit",
        "aggregation",
        "total",
        "count",
        "mean",
        "median",
        "min",
        "max",
        "stddev",
        "p10",
        "p25",
        "p75",
        "p90",
        "previous_value",
        "change",
        "change_percent",
    ]

    write_csv(
        os.path.join(output_dir, "weekly.csv"),
        fields,
        weekly_rows,
    )

    write_csv(
        os.path.join(output_dir, "monthly.csv"),
        fields,
        monthly_rows,
    )

    write_json(
        os.path.join(output_dir, "baseline.json"),
        baseline,
    )

    write_json(
        os.path.join(output_dir, "trends.json"),
        trends,
    )

    write_json(
        os.path.join(output_dir, "sleep.json"),
        sleep_nights,
    )

    write_json(
        os.path.join(output_dir, "ai_health.json"),
        ai_health,
    )

    # --------------------------------------------------------
    # Summary
    # --------------------------------------------------------

    print()
    print("=" * 70)
    print("Analysis complete.")
    print("=" * 70)

    print(f"Daily metrics : {len(daily):,}")

    for metric, by_date in sorted(daily.items()):
        print(f"  {metric:35s} {len(by_date):,} days")

    print()
    print(f"Body metrics  : {len(body_daily):,}")
    print(f"Workout count : {len(workouts):,}")

    for activity_name, summary in sorted(
        workout_summary["by_activity"].items()
    ):
        print(
            f"  {activity_name:35s} "
            f"{summary['count']:,}"
        )

    print()
    print(f"Sleep nights  : {len(sleep_nights):,}")
    print()
    print(f"Output: {output_dir}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Parse a large Apple Health export.xml with streaming XML parsing."
    )

    parser.add_argument("input_file")
    parser.add_argument("output_dir")

    args = parser.parse_args()

    main(
        args.input_file,
        args.output_dir,
    )
