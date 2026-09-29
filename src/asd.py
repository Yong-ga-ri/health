#!/usr/bin/env python3

import argparse
import csv
import json
import math
import os
import statistics
import xml.etree.ElementTree as ET
from collections import defaultdict
from datetime import datetime, timedelta


# =========================================================
# Configuration
# =========================================================

TARGET_TYPES = {
    "HKQuantityTypeIdentifierVO2Max": {
        "key": "vo2max",
        "name": "VO2 Max",
        "unit": "mL/kg/min",
    },
    "HKQuantityTypeIdentifierRestingHeartRate": {
        "key": "resting_heart_rate",
        "name": "Resting Heart Rate",
        "unit": "count/min",
    },
    "HKQuantityTypeIdentifierHeartRateVariabilitySDNN": {
        "key": "hrv",
        "name": "Heart Rate Variability SDNN",
        "unit": "ms",
    },
    "HKQuantityTypeIdentifierWalkingHeartRateAverage": {
        "key": "walking_heart_rate",
        "name": "Walking Heart Rate",
        "unit": "count/min",
    },
    "HKQuantityTypeIdentifierHeartRateRecoveryOneMinute": {
        "key": "heart_rate_recovery",
        "name": "Heart Rate Recovery 1 Minute",
        "unit": "count/min",
    },
}

TARGET_BY_KEY = {
    config["key"]: config
    for config in TARGET_TYPES.values()
}

# =========================================================
# Parsing
# =========================================================

def parse_date(value):
    if not value:
        return None

    formats = [
        "%Y-%m-%d %H:%M:%S %z",
        "%Y-%m-%d %H:%M:%S %Z",
    ]

    for fmt in formats:
        try:
            return datetime.strptime(value, fmt)
        except ValueError:
            continue

    return None


def parse_value(value):
    if value is None:
        return None

    try:
        number = float(value)

        if math.isnan(number) or math.isinf(number):
            return None

        return number

    except ValueError:
        return None


# =========================================================
# Statistical helpers
# =========================================================

def mean(values):
    return statistics.mean(values) if values else None


def median(values):
    return statistics.median(values) if values else None


def stddev(values):
    if len(values) < 2:
        return 0.0 if values else None

    return statistics.stdev(values)


def percentile(values, percentile_value):
    if not values:
        return None

    values = sorted(values)

    if len(values) == 1:
        return values[0]

    position = (
        percentile_value / 100
    ) * (len(values) - 1)

    lower = math.floor(position)
    upper = math.ceil(position)

    if lower == upper:
        return values[lower]

    weight = position - lower

    return (
        values[lower] * (1 - weight)
        + values[upper] * weight
    )


def safe_change(current, previous):
    if (
        current is None
        or previous is None
        or previous == 0
    ):
        return None

    return current - previous


def safe_change_percent(current, previous):
    if (
        current is None
        or previous is None
        or previous == 0
    ):
        return None

    return (
        (current - previous)
        / abs(previous)
    ) * 100


# =========================================================
# Trend calculation
# =========================================================

def linear_slope(values):
    """
    Simple least-squares slope.

    x = 0, 1, 2, ...
    y = metric value
    """

    if len(values) < 2:
        return None

    n = len(values)

    x_mean = (
        sum(range(n)) / n
    )

    y_mean = statistics.mean(values)

    numerator = sum(
        (
            x - x_mean
        ) * (
            y - y_mean
        )
        for x, y in enumerate(values)
    )

    denominator = sum(
        (
            x - x_mean
        ) ** 2
        for x in range(n)
    )

    if denominator == 0:
        return None

    return numerator / denominator


def trend_direction(slope, tolerance=0.0):
    if slope is None:
        return "insufficient_data"

    if slope > tolerance:
        return "increasing"

    if slope < -tolerance:
        return "decreasing"

    return "stable"


# =========================================================
# Aggregation
# =========================================================

def summarize_values(values):

    if not values:
        return None

    sorted_values = sorted(values)

    return {
        "count": len(values),
        "mean": mean(values),
        "median": median(values),
        "min": min(values),
        "max": max(values),
        "stddev": stddev(values),
        "p10": percentile(values, 10),
        "p25": percentile(values, 25),
        "p75": percentile(values, 75),
        "p90": percentile(values, 90),
    }


def get_week_start(date):
    """
    Monday as beginning of week.
    """

    return (
        date - timedelta(
            days=date.weekday()
        )
    ).date()


# =========================================================
# CSV writer
# =========================================================

def write_csv(
    path,
    fieldnames,
    rows,
):

    with open(
        path,
        "w",
        newline="",
        encoding="utf-8-sig",
    ) as f:

        writer = csv.DictWriter(
            f,
            fieldnames=fieldnames,
        )

        writer.writeheader()

        writer.writerows(rows)


# =========================================================
# Main
# =========================================================

def main(input_file, output_dir):

    os.makedirs(
        output_dir,
        exist_ok=True,
    )

    # -----------------------------------------------------
    # measurements[type] = [
    #     {
    #         date,
    #         value,
    #         unit,
    #         source
    #     }
    # ]
    # -----------------------------------------------------

    measurements = defaultdict(list)

    total_records = 0
    target_records = 0

    print(
        f"Scanning: {input_file}"
    )

    print(
        "\nTarget metrics:"
    )

    for record_type, config in TARGET_TYPES.items():
        print(
            f"  {config['key']}"
            f" <- {record_type}"
        )

    print()

    # =====================================================
    # XML streaming parse
    # =====================================================

    context = ET.iterparse(
        input_file,
        events=("end",),
    )

    for event, elem in context:

        if elem.tag != "Record":
            continue

        total_records += 1

        record_type = elem.attrib.get(
            "type"
        )

        if record_type not in TARGET_TYPES:
            elem.clear()
            continue

        value = parse_value(
            elem.attrib.get("value")
        )

        date = parse_date(
            elem.attrib.get("startDate")
        )

        if (
            value is None
            or date is None
        ):
            elem.clear()
            continue

        config = TARGET_TYPES[
            record_type
        ]

        measurements[
            config["key"]
        ].append(
            {
                "date": date,
                "value": value,
                "unit": elem.attrib.get(
                    "unit",
                    config["unit"],
                ),
                "source": elem.attrib.get(
                    "sourceName",
                    "UNKNOWN",
                ),
            }
        )

        target_records += 1

        elem.clear()

        if total_records % 100000 == 0:
            print(
                f"Processed "
                f"{total_records:,} records..."
            )

    print()
    print(
        f"Total records: "
        f"{total_records:,}"
    )

    print(
        f"Target records: "
        f"{target_records:,}"
    )

    # =====================================================
    # Sort measurements
    # =====================================================

    for key in measurements:

        measurements[key].sort(
            key=lambda x: x["date"]
        )

    # =====================================================
    # measurements.csv
    # =====================================================

    measurement_rows = []

    for key, records in measurements.items():

        config = next(
            value
            for value in TARGET_TYPES.values()
            if value["key"] == key
        )

        for record in records:

            measurement_rows.append(
                {
                    "date": record["date"].isoformat(),
                    "metric": key,
                    "name": config["name"],
                    "value": record["value"],
                    "unit": record["unit"],
                    "source": record["source"],
                }
            )

    measurement_rows.sort(
        key=lambda x: (
            x["date"],
            x["metric"],
        )
    )

    write_csv(
        os.path.join(
            output_dir,
            "measurements.csv",
        ),
        [
            "date",
            "metric",
            "name",
            "value",
            "unit",
            "source",
        ],
        measurement_rows,
    )

    # =====================================================
    # Daily buckets
    # =====================================================

    daily_buckets = defaultdict(
        lambda: defaultdict(list)
    )

    weekly_buckets = defaultdict(
        lambda: defaultdict(list)
    )

    monthly_buckets = defaultdict(
        lambda: defaultdict(list)
    )

    for key, records in measurements.items():

        for record in records:

            date = record["date"]

            day = date.date()

            week = get_week_start(date)

            month = date.strftime(
                "%Y-%m"
            )

            value = record["value"]

            daily_buckets[key][day].append(
                value
            )

            weekly_buckets[key][week].append(
                value
            )

            monthly_buckets[key][month].append(
                value
            )

    # =====================================================
    # Daily CSV
    # =====================================================

    daily_rows = []

    for key in TARGET_TYPES:

        # config = next(
        #     value
        #     for value in TARGET_TYPES.values()
        #     if value["key"] == key
        # )
        for key in TARGET_BY_KEY:
            config = TARGET_BY_KEY[key]

        for day in sorted(
            daily_buckets[key]
        ):

            stats = summarize_values(
                daily_buckets[key][day]
            )

            row = {
                "date": day.isoformat(),
                "metric": key,
                "name": config["name"],
                "unit": config["unit"],
                **stats,
            }

            daily_rows.append(row)

    write_csv(
        os.path.join(
            output_dir,
            "daily.csv",
        ),
        [
            "date",
            "metric",
            "name",
            "unit",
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
        ],
        daily_rows,
    )

    # =====================================================
    # Weekly CSV
    # =====================================================

    weekly_rows = []

    for key in TARGET_TYPES:
        
        for key in TARGET_BY_KEY:
            config = TARGET_BY_KEY[key]

        # config = next(
        #     value
        #     for value in TARGET_TYPES.values()
        #     if value["key"] == key
        # )

        previous = None

        for week in sorted(
            weekly_buckets[key]
        ):

            stats = summarize_values(
                weekly_buckets[key][week]
            )

            current = stats["median"]

            weekly_rows.append(
                {
                    "week": week.isoformat(),
                    "metric": key,
                    "name": config["name"],
                    "unit": config["unit"],
                    **stats,
                    "previous_median": previous,
                    "change": safe_change(
                        current,
                        previous,
                    ),
                    "change_percent":
                        safe_change_percent(
                            current,
                            previous,
                        ),
                }
            )

            previous = current

    write_csv(
        os.path.join(
            output_dir,
            "weekly.csv",
        ),
        [
            "week",
            "metric",
            "name",
            "unit",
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
            "previous_median",
            "change",
            "change_percent",
        ],
        weekly_rows,
    )

    # =====================================================
    # Monthly CSV
    # =====================================================

    monthly_rows = []

    for key in TARGET_TYPES:

        # config = next(
        #     value
        #     for value in TARGET_TYPES.values()
        #     if value["key"] == key
        # )

        for key in TARGET_BY_KEY:
            config = TARGET_BY_KEY[key]

        previous = None

        for month in sorted(
            monthly_buckets[key]
        ):

            stats = summarize_values(
                monthly_buckets[key][month]
            )

            current = stats["median"]

            monthly_rows.append(
                {
                    "month": month,
                    "metric": key,
                    "name": config["name"],
                    "unit": config["unit"],
                    **stats,
                    "previous_median": previous,
                    "change": safe_change(
                        current,
                        previous,
                    ),
                    "change_percent":
                        safe_change_percent(
                            current,
                            previous,
                        ),
                }
            )

            previous = current

    write_csv(
        os.path.join(
            output_dir,
            "monthly.csv",
        ),
        [
            "month",
            "metric",
            "name",
            "unit",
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
            "previous_median",
            "change",
            "change_percent",
        ],
        monthly_rows,
    )

    # =====================================================
    # Baseline
    #
    # 기본적으로 전체 관측 기간을 baseline으로 사용.
    # 데이터가 충분히 쌓이면 최근 12개월 baseline도
    # 별도로 계산한다.
    # =====================================================

    baseline = {}

    # for key in TARGET_TYPES:
    for key in TARGET_BY_KEY:
        records = measurements[key]

        if not records:
            continue

        values = [
            record["value"]
            for record in records
        ]

        stats = summarize_values(values)

        first_date = records[0]["date"]
        last_date = records[-1]["date"]

        baseline[key] = {
            "name": TARGET_TYPES[key]["name"],
            "unit": TARGET_TYPES[key]["unit"],
            "period": {
                "start": first_date.isoformat(),
                "end": last_date.isoformat(),
            },
            **stats,
        }

    with open(
        os.path.join(
            output_dir,
            "baseline.json",
        ),
        "w",
        encoding="utf-8",
    ) as f:

        json.dump(
            baseline,
            f,
            ensure_ascii=False,
            indent=2,
        )

    # =====================================================
    # Trend calculation
    # =====================================================

    trends = {}

    # for key in TARGET_TYPES:
    for key in TARGET_BY_KEY:

        records = measurements[key]

        if not records:
            continue

        # -------------------------------------------------
        # 전체 기록
        # -------------------------------------------------

        values = [
            record["value"]
            for record in records
        ]

        # -------------------------------------------------
        # 월별 median
        #
        # raw measurement를 직접 회귀시키는 대신
        # 월별 대표값을 이용해서 장기 trend 계산.
        # -------------------------------------------------

        monthly_values = []

        for month in sorted(
            monthly_buckets[key]
        ):

            monthly_values.append(
                statistics.median(
                    monthly_buckets[key][month]
                )
            )

        # -------------------------------------------------
        # 최근 12개월
        # -------------------------------------------------

        recent_12 = records

        if records:

            last_date = records[-1]["date"]

            cutoff = (
                last_date
                - timedelta(days=365)
            )

            recent_12 = [
                record
                for record in records
                if record["date"] >= cutoff
            ]

        recent_values = [
            record["value"]
            for record in recent_12
        ]

        recent_stats = summarize_values(
            recent_values
        )

        # -------------------------------------------------
        # 전체 baseline
        # -------------------------------------------------

        baseline_mean = statistics.mean(
            values
        )

        baseline_std = (
            statistics.stdev(values)
            if len(values) >= 2
            else 0
        )

        current = values[-1]

        z_score = None

        if baseline_std > 0:

            z_score = (
                current - baseline_mean
            ) / baseline_std

        # -------------------------------------------------
        # Trend
        # -------------------------------------------------

        slope = linear_slope(
            monthly_values
        )

        direction = trend_direction(
            slope
        )

        # -------------------------------------------------
        # 최근 30일
        # -------------------------------------------------

        cutoff_30 = (
            records[-1]["date"]
            - timedelta(days=30)
        )

        recent_30_records = [
            record
            for record in records
            if record["date"] >= cutoff_30
        ]

        recent_30_values = [
            record["value"]
            for record in recent_30_records
        ]

        recent_30_stats = summarize_values(
            recent_30_values
        )

        trends[key] = {
            "name": TARGET_TYPES[key]["name"],
            "unit": TARGET_TYPES[key]["unit"],

            "current": {
                "date": records[-1]["date"].isoformat(),
                "value": current,
            },

            "baseline": {
                "mean": baseline_mean,
                "stddev": baseline_std,
                "z_score": z_score,
            },

            "recent_30_days": recent_30_stats,

            "recent_12_months": recent_stats,

            "long_term": {
                "monthly_slope": slope,
                "direction": direction,
                "months": len(monthly_values),
            },
        }

    with open(
        os.path.join(
            output_dir,
            "trends.json",
        ),
        "w",
        encoding="utf-8",
    ) as f:

        json.dump(
            trends,
            f,
            ensure_ascii=False,
            indent=2,
        )

    # =====================================================
    # AI Health Dataset
    # =====================================================

    ai_metrics = {}

    for key, trend in trends.items():

        current = trend["current"]
        baseline_info = trend["baseline"]

        baseline_mean = (
            baseline_info["mean"]
        )

        current_value = current["value"]

        change = safe_change(
            current_value,
            baseline_mean,
        )

        change_percent = (
            safe_change_percent(
                current_value,
                baseline_mean,
            )
        )

        ai_metrics[key] = {
            "name": trend["name"],
            "unit": trend["unit"],

            "current": current,

            "baseline": {
                "mean": baseline_mean,
                "stddev": baseline_info[
                    "stddev"
                ],
            },

            "current_vs_baseline": {
                "absolute_change": change,
                "percent_change": change_percent,
                "z_score": baseline_info[
                    "z_score"
                ],
            },

            "recent_30_days": trend[
                "recent_30_days"
            ],

            "recent_12_months": trend[
                "recent_12_months"
            ],

            "long_term_trend": trend[
                "long_term"
            ],
        }

    ai_dataset = {
        "schema_version": "1.0",

        "generated_at": datetime.now().astimezone().isoformat(),

        "purpose": (
            "Longitudinal personal health "
            "metric analysis for AI interpretation."
        ),

        "important_note": (
            "Values describe statistical changes "
            "in personal measurements over time. "
            "They are not medical diagnoses or "
            "normal/abnormal classifications."
        ),

        "metrics": ai_metrics,
    }

    with open(
        os.path.join(
            output_dir,
            "ai_health.json",
        ),
        "w",
        encoding="utf-8",
    ) as f:

        json.dump(
            ai_dataset,
            f,
            ensure_ascii=False,
            indent=2,
        )

    # =====================================================
    # Done
    # =====================================================

    print()
    print("Analysis complete.")
    print()
    print(
        f"Output directory: "
        f"{output_dir}"
    )
    print()
    print("Generated:")
    print("  measurements.csv")
    print("  daily.csv")
    print("  weekly.csv")
    print("  monthly.csv")
    print("  baseline.json")
    print("  trends.json")
    print("  ai_health.json")


# =========================================================
# CLI
# =========================================================

if __name__ == "__main__":

    parser = argparse.ArgumentParser(
        description=(
            "Analyze longitudinal Apple Health "
            "metrics for AI-assisted health analysis."
        )
    )

    parser.add_argument(
        "input",
        help="Path to Apple Health export XML",
    )

    parser.add_argument(
        "--output",
        default="health_analysis",
        help=(
            "Output directory "
            "(default: health_analysis)"
        ),
    )

    args = parser.parse_args()

    main(
        args.input,
        args.output,
    )