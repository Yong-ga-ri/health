import argparse
import xml.etree.ElementTree as ET
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime


TARGET_TYPES = {
    "HKQuantityTypeIdentifierStepCount": "StepCount",
    "HKQuantityTypeIdentifierDistanceWalkingRunning": "DistanceWalkingRunning",
    "HKQuantityTypeIdentifierActiveEnergyBurned": "ActiveEnergyBurned",
    "HKQuantityTypeIdentifierFlightsClimbed": "FlightsClimbed",
}


@dataclass
class Record:
    source: str
    start: datetime
    end: datetime
    value: float


def local_name(tag: str) -> str:
    if "}" in tag:
        return tag.rsplit("}", 1)[1]
    return tag


def parse_datetime(value: str) -> datetime:
    return datetime.strptime(value, "%Y-%m-%d %H:%M:%S %z")


def parse_record(elem):
    record_type = elem.attrib.get("type")

    if record_type not in TARGET_TYPES:
        return None

    try:
        return (
            TARGET_TYPES[record_type],
            Record(
                source=elem.attrib.get("sourceName", "UNKNOWN"),
                start=parse_datetime(elem.attrib["startDate"]),
                end=parse_datetime(elem.attrib["endDate"]),
                value=float(elem.attrib["value"]),
            ),
        )
    except (KeyError, ValueError):
        return None


def overlap_ratio(a: Record, b: Record) -> float:
    overlap_start = max(a.start, b.start)
    overlap_end = min(a.end, b.end)

    if overlap_end <= overlap_start:
        return 0.0

    overlap = (overlap_end - overlap_start).total_seconds()

    a_duration = (a.end - a.start).total_seconds()
    b_duration = (b.end - b.start).total_seconds()

    # 대부분의 Apple Health record는 interval이 있지만
    # 혹시 instantaneous record가 있으면 overlap 자체를 100%로 취급
    if a_duration <= 0 or b_duration <= 0:
        return 1.0

    return overlap / min(a_duration, b_duration)


def value_diff_ratio(a: Record, b: Record) -> float:
    denominator = max(abs(a.value), abs(b.value))

    if denominator == 0:
        return 0.0

    return abs(a.value - b.value) / denominator


def analyze_metric(records_by_source):
    sources = sorted(records_by_source)

    # source pair -> 통계
    stats = {}

    for i in range(len(sources)):
        for j in range(i + 1, len(sources)):
            source_a = sources[i]
            source_b = sources[j]

            records_a = records_by_source[source_a]
            records_b = records_by_source[source_b]

            records_a.sort(key=lambda r: r.start)
            records_b.sort(key=lambda r: r.start)

            pair_key = (source_a, source_b)

            stats[pair_key] = {
                "overlaps": 0,
                "overlap_sum": 0.0,
                "diff_sum": 0.0,
                "diff_5": 0,
                "diff_10": 0,
                "diff_20": 0,
            }

            b_index = 0

            for a in records_a:

                while (
                    b_index < len(records_b)
                    and records_b[b_index].end <= a.start
                ):
                    b_index += 1

                k = b_index

                while (
                    k < len(records_b)
                    and records_b[k].start < a.end
                ):
                    b = records_b[k]

                    overlap = overlap_ratio(a, b)

                    if overlap >= 0.8:
                        diff = value_diff_ratio(a, b)

                        s = stats[pair_key]

                        s["overlaps"] += 1
                        s["overlap_sum"] += overlap
                        s["diff_sum"] += diff

                        if diff <= 0.05:
                            s["diff_5"] += 1

                        if diff <= 0.10:
                            s["diff_10"] += 1

                        if diff <= 0.20:
                            s["diff_20"] += 1

                    k += 1

    return stats


def print_metric(metric, records_by_source):
    print()
    print("=" * 80)
    print(f"[{metric}]")
    print("=" * 80)

    for source, records in sorted(records_by_source.items()):
        print(f"  {source}: {len(records):,}")

    if len(records_by_source) < 2:
        print("  → source comparison unnecessary")
        return

    stats = analyze_metric(records_by_source)

    for (source_a, source_b), s in stats.items():
        count = s["overlaps"]

        if count == 0:
            continue

        avg_overlap = s["overlap_sum"] / count
        avg_diff = s["diff_sum"] / count

        print()
        print(f"{source_a} ↔ {source_b}")
        print(f"  overlaps       : {count:,}")
        print(f"  avg overlap    : {avg_overlap * 100:.1f}%")
        print(f"  avg value diff : {avg_diff * 100:.1f}%")
        print(
            f"  diff <= 5%     : "
            f"{s['diff_5'] / count * 100:.1f}%"
        )
        print(
            f"  diff <= 10%    : "
            f"{s['diff_10'] / count * 100:.1f}%"
        )
        print(
            f"  diff <= 20%    : "
            f"{s['diff_20'] / count * 100:.1f}%"
        )


def main():
    parser = argparse.ArgumentParser()

    parser.add_argument(
        "xml_path",
        help="Apple Health export XML",
    )

    args = parser.parse_args()

    records_by_metric = defaultdict(
        lambda: defaultdict(list)
    )

    processed = 0

    print(f"Reading: {args.xml_path}")

    for _, elem in ET.iterparse(
        args.xml_path,
        events=("end",),
    ):
        if local_name(elem.tag) != "Record":
            continue

        result = parse_record(elem)

        if result:
            metric, record = result
            records_by_metric[metric][record.source].append(record)

        processed += 1

        if processed % 200_000 == 0:
            print(f"  processed: {processed:,}")

        elem.clear()

    print()
    print("Analysis complete.")

    for metric in TARGET_TYPES.values():
        print_metric(
            metric,
            records_by_metric[metric],
        )


if __name__ == "__main__":
    main()