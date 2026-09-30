from pathlib import Path
from collections import Counter, defaultdict
from datetime import datetime
import xml.etree.ElementTree as ET


BASE_DIR = Path(__file__).resolve().parent.parent
path = BASE_DIR / "data/source/export_cda.xml"

print("Parsing:", path)

root = ET.parse(path).getroot()


def local_name(tag):
    return tag.split("}")[-1]


def find_descendant(element, name):
    for child in element.iter():
        if local_name(child.tag) == name:
            return child

    return None


def find_descendants(element, name):
    return [
        child
        for child in element.iter()
        if local_name(child.tag) == name
    ]


def parse_timestamp(value):
    """
    CDA timestamp 예:
        20240219150733+0900
        20240219150733
    """

    if not value:
        return None

    formats = [
        "%Y%m%d%H%M%S%z",
        "%Y%m%d%H%M%S",
        "%Y%m%d%H%M%z",
        "%Y%m%d%H%M",
    ]

    for fmt in formats:
        try:
            return datetime.strptime(value, fmt)
        except ValueError:
            pass

    return None


# -------------------------------------------------------------------
# Counters / containers
# -------------------------------------------------------------------

observation_count = 0

type_counter = Counter()
source_counter = Counter()
source_type_counter = Counter()

# type -> statistics
type_stats = defaultdict(
    lambda: {
        "count": 0,
        "units": Counter(),
        "sources": Counter(),
        "values": [],
        "timestamps": [],
    }
)

# 실제 데이터가 어떻게 생겼는지 확인하기 위한 샘플
samples = defaultdict(list)

MAX_SAMPLES_PER_TYPE = 5


# -------------------------------------------------------------------
# Parse
# -------------------------------------------------------------------

for observation in root.iter():

    if local_name(observation.tag) != "observation":
        continue

    observation_count += 1

    # ---------------------------------------------------------------
    # type
    # ---------------------------------------------------------------

    type_element = find_descendant(
        observation,
        "type",
    )

    type_name = (
        type_element.text.strip()
        if type_element is not None and type_element.text
        else "UNKNOWN"
    )

    # ---------------------------------------------------------------
    # source
    # ---------------------------------------------------------------

    source_element = find_descendant(
        observation,
        "sourceName",
    )

    source_name = (
        source_element.text.strip()
        if source_element is not None and source_element.text
        else "UNKNOWN"
    )

    # ---------------------------------------------------------------
    # value
    #
    # CDA에는 value가 두 개 있을 수 있음.
    #
    # <value>25.72</value>
    #
    # <value xsi:type="PQ"
    #        value="25.72"
    #        unit="count"/>
    #
    # 실제 measurement는 attribute value를 가진 PQ value를 사용.
    # ---------------------------------------------------------------

    value_element = None

    for candidate in find_descendants(observation, "value"):

        if "value" in candidate.attrib:

            # xsi:type=PQ 등을 확인
            value_element = candidate
            break

    raw_value = None
    unit = None

    if value_element is not None:

        raw_value = value_element.attrib.get("value")
        unit = value_element.attrib.get("unit")

    # 혹시 attribute value가 없는 경우 fallback
    if raw_value is None:

        candidate = find_descendant(
            observation,
            "value",
        )

        if candidate is not None and candidate.text:
            raw_value = candidate.text.strip()

    numeric_value = None

    if raw_value is not None:

        try:
            numeric_value = float(raw_value)
        except ValueError:
            pass

    # ---------------------------------------------------------------
    # timestamp
    # ---------------------------------------------------------------

    effective_time = find_descendant(
        observation,
        "effectiveTime",
    )

    start_time = None
    end_time = None

    if effective_time is not None:

        low = next(
            (
                child
                for child in effective_time
                if local_name(child.tag) == "low"
            ),
            None,
        )

        high = next(
            (
                child
                for child in effective_time
                if local_name(child.tag) == "high"
            ),
            None,
        )

        if low is not None:
            start_time = low.attrib.get("value")

        if high is not None:
            end_time = high.attrib.get("value")

    # ----------------------------------------------------------------
    # Counters
    # ----------------------------------------------------------------

    type_counter[type_name] += 1
    source_counter[source_name] += 1
    source_type_counter[(source_name, type_name)] += 1

    # ----------------------------------------------------------------
    # Type statistics
    # ----------------------------------------------------------------

    stats = type_stats[type_name]

    stats["count"] += 1
    stats["sources"][source_name] += 1

    if unit:
        stats["units"][unit] += 1

    if numeric_value is not None:
        stats["values"].append(numeric_value)

    timestamp = parse_timestamp(start_time)

    if timestamp is not None:
        stats["timestamps"].append(timestamp)

    # ----------------------------------------------------------------
    # Samples
    # ----------------------------------------------------------------

    if len(samples[type_name]) < MAX_SAMPLES_PER_TYPE:

        samples[type_name].append(
            {
                "source": source_name,
                "value": raw_value,
                "unit": unit,
                "start": start_time,
                "end": end_time,
            }
        )


# ===================================================================
# Output
# ===================================================================

print()
print("=" * 80)
print("OBSERVATIONS")
print("=" * 80)

print(f"Total observations: {observation_count:,}")


# -------------------------------------------------------------------
# HealthKit Types
# -------------------------------------------------------------------

print()
print("=" * 80)
print("HEALTHKIT TYPES")
print("=" * 80)

for type_name, count in type_counter.most_common():

    stats = type_stats[type_name]

    units = ", ".join(
        f"{unit} ({unit_count:,})"
        for unit, unit_count
        in stats["units"].most_common()
    )

    print()
    print(f"{type_name}")
    print(f"  count:   {count:,}")
    print(f"  units:   {units or 'UNKNOWN'}")


# -------------------------------------------------------------------
# Sources
# -------------------------------------------------------------------

print()
print("=" * 80)
print("SOURCES")
print("=" * 80)

for source_name, count in source_counter.most_common():

    print(f"{count:>10,}  {source_name}")


# -------------------------------------------------------------------
# Source × Type
# -------------------------------------------------------------------

print()
print("=" * 80)
print("SOURCE × TYPE")
print("=" * 80)

current_source = None

for (source_name, type_name), count in sorted(
    source_type_counter.items(),
    key=lambda item: (
        item[0][0],
        -item[1],
        item[0][1],
    ),
):

    if source_name != current_source:

        if current_source is not None:
            print()

        print()
        print(f"[{source_name}]")

        current_source = source_name

    print(
        f"  {count:>10,}  {type_name}"
    )


# -------------------------------------------------------------------
# Type Details
# -------------------------------------------------------------------

print()
print("=" * 80)
print("TYPE DETAILS")
print("=" * 80)

for type_name, count in type_counter.most_common():

    stats = type_stats[type_name]

    values = stats["values"]
    timestamps = stats["timestamps"]

    print()
    print(f"[{type_name}]")

    print(f"  count: {count:,}")

    # Units
    print("  units:")

    for unit, unit_count in stats["units"].most_common():
        print(
            f"    {unit}: {unit_count:,}"
        )

    # Sources
    print("  sources:")

    for source, source_count in stats["sources"].most_common():
        print(
            f"    {source}: {source_count:,}"
        )

    # Numeric values
    if values:

        print(f"  min:    {min(values):.6f}")
        print(f"  max:    {max(values):.6f}")

    else:

        print("  min:    N/A")
        print("  max:    N/A")

    # Timestamp
    if timestamps:

        earliest = min(timestamps)
        latest = max(timestamps)

        print(
            f"  from:   {earliest.isoformat()}"
        )

        print(
            f"  to:     {latest.isoformat()}"
        )

    else:

        print("  from:   N/A")
        print("  to:     N/A")


# -------------------------------------------------------------------
# Samples
# -------------------------------------------------------------------

print()
print("=" * 80)
print("SAMPLES")
print("=" * 80)

for type_name, type_samples in samples.items():

    print()
    print(f"[{type_name}]")

    for index, sample in enumerate(type_samples, start=1):

        print(f"  #{index}")

        print(
            f"    source: {sample['source']}"
        )

        print(
            f"    value:  {sample['value']}"
        )

        print(
            f"    unit:   {sample['unit']}"
        )

        print(
            f"    start:  {sample['start']}"
        )

        print(
            f"    end:    {sample['end']}"
        )


print()
print("=" * 80)
print("DONE")
print("=" * 80)