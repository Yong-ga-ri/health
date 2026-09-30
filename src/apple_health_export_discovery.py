import argparse
import xml.etree.ElementTree as ET
from collections import defaultdict
from datetime import datetime


def parse_args():
    parser = argparse.ArgumentParser()
    parser.add_argument("xml_path")
    return parser.parse_args()


def parse_date(value):
    if not value:
        return None

    try:
        return datetime.strptime(value, "%Y-%m-%d %H:%M:%S %z")
    except ValueError:
        return None

def local_name(tag):
    return tag.rsplit("}", 1)[-1]

def main():
    args = parse_args()

    stats = defaultdict(
        lambda: {
            "count": 0,
            "units": set(),
            "sources": set(),
            "first_date": None,
            "last_date": None,
            "values": defaultdict(int),
        }
    )

    total_records = 0

    for event, elem in ET.iterparse(args.xml_path, events=("end",)):
        if local_name(elem.tag) != "Record":
            continue

        total_records += 1

        record_type = elem.attrib.get("type")

        if not record_type:
            elem.clear()
            continue

        item = stats[record_type]

        item["count"] += 1

        unit = elem.attrib.get("unit")
        if unit:
            item["units"].add(unit)

        source = elem.attrib.get("sourceName")
        if source:
            item["sources"].add(source)

        start_date = parse_date(elem.attrib.get("startDate"))
        end_date = parse_date(elem.attrib.get("endDate"))

        if start_date:
            if item["first_date"] is None or start_date < item["first_date"]:
                item["first_date"] = start_date

        if end_date:
            if item["last_date"] is None or end_date > item["last_date"]:
                item["last_date"] = end_date

        # Category / enum 타입은 value 종류도 집계
        value = elem.attrib.get("value")

        if value and not unit:
            item["values"][value] += 1

        elem.clear()

    print(f"Total records: {total_records:,}")
    print(f"Record types:  {len(stats):,}")
    print()

    for record_type, item in sorted(
        stats.items(),
        key=lambda x: x[1]["count"],
        reverse=True,
    ):
        print(record_type)
        print(f"  count:   {item['count']:,}")

        if item["units"]:
            print(f"  units:   {', '.join(sorted(item['units']))}")

        if item["first_date"] and item["last_date"]:
            print(
                f"  date:    "
                f"{item['first_date'].isoformat()} "
                f"→ "
                f"{item['last_date'].isoformat()}"
            )

        if item["sources"]:
            print(
                f"  sources: "
                f"{', '.join(sorted(item['sources']))}"
            )

        if item["values"]:
            print("  values:")

            for value, count in sorted(
                item["values"].items(),
                key=lambda x: x[1],
                reverse=True,
            ):
                print(f"    {count:,}  {value}")

        print()


if __name__ == "__main__":
    main()