import argparse
import xml.etree.ElementTree as ET
from collections import defaultdict


TARGET_TYPES = {
    "HKQuantityTypeIdentifierHeartRate",
    "HKQuantityTypeIdentifierRestingHeartRate",
    "HKQuantityTypeIdentifierHeartRateVariabilitySDNN",
    "HKQuantityTypeIdentifierVO2Max",
    "HKQuantityTypeIdentifierOxygenSaturation",
    "HKQuantityTypeIdentifierRespiratoryRate",
    "HKQuantityTypeIdentifierStepCount",
    "HKQuantityTypeIdentifierActiveEnergyBurned",
    "HKQuantityTypeIdentifierBasalEnergyBurned",
    "HKQuantityTypeIdentifierDistanceWalkingRunning",
    "HKQuantityTypeIdentifierAppleExerciseTime",
    "HKQuantityTypeIdentifierAppleStandTime",
    "HKQuantityTypeIdentifierFlightsClimbed",
    "HKQuantityTypeIdentifierBodyMass",
    "HKQuantityTypeIdentifierBodyMassIndex",
    "HKQuantityTypeIdentifierBodyFatPercentage",
    "HKQuantityTypeIdentifierLeanBodyMass",
    "HKQuantityTypeIdentifierWalkingHeartRateAverage",
    "HKQuantityTypeIdentifierHeartRateRecoveryOneMinute",
    "HKCategoryTypeIdentifierSleepAnalysis",
}


def parse_args():
    parser = argparse.ArgumentParser()
    parser.add_argument("xml_path")
    return parser.parse_args()


def local_name(tag):
    return tag.rsplit("}", 1)[-1]


def main():
    args = parse_args()

    stats = defaultdict(
        lambda: defaultdict(
            lambda: {
                "count": 0,
                "first_date": None,
                "last_date": None,
            }
        )
    )

    for _, elem in ET.iterparse(args.xml_path, events=("end",)):
        if local_name(elem.tag) != "Record":
            continue

        record_type = elem.attrib.get("type")

        if record_type not in TARGET_TYPES:
            elem.clear()
            continue

        source = elem.attrib.get("sourceName", "(unknown)")
        item = stats[record_type][source]

        item["count"] += 1

        start = elem.attrib.get("startDate")
        end = elem.attrib.get("endDate")

        if start:
            if item["first_date"] is None or start < item["first_date"]:
                item["first_date"] = start

        if end:
            if item["last_date"] is None or end > item["last_date"]:
                item["last_date"] = end

        elem.clear()

    for record_type in sorted(stats):
        print(record_type)

        sources = stats[record_type]

        for source, item in sorted(
            sources.items(),
            key=lambda x: x[1]["count"],
            reverse=True,
        ):
            print(
                f"  {item['count']:>8,}  "
                f"{source}  "
                f"({item['first_date']} → {item['last_date']})"
            )

        print()


if __name__ == "__main__":
    main()