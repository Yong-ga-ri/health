from pathlib import Path
from collections import Counter, defaultdict
from datetime import datetime
import re
import xml.etree.ElementTree as ET

BASE_DIR = Path(__file__).resolve().parent.parent
path = BASE_DIR / "data/source/export_cda.xml"
print("Parsing:", path)
root = ET.parse(path).getroot()

def local_name(tag):
    return tag.split("}")[-1]

def descendants(element, name):
    return [x for x in element.iter() if local_name(x.tag) == name]

def first_descendant(element, name):
    for x in element.iter():
        if local_name(x.tag) == name:
            return x
    return None

def text_of(element, name):
    x = first_descendant(element, name)
    return x.text.strip() if x is not None and x.text else None

def parse_timestamp(value):
    if not value:
        return None
    for fmt in ("%Y%m%d%H%M%S%z", "%Y%m%d%H%M%S",
                "%Y%m%d%H%M%z", "%Y%m%d%H%M",
                "%Y%m%d%z", "%Y%m%d"):
        try:
            return datetime.strptime(value, fmt)
        except ValueError:
            pass
    return None

# -------------------------------------------------------------------
# Whole-document inventory
# -------------------------------------------------------------------
tag_counter = Counter()
attribute_counter = Counter()

for element in root.iter():
    tag_counter[local_name(element.tag)] += 1
    for attr in element.attrib:
        attribute_counter[local_name(attr)] += 1

# -------------------------------------------------------------------
# Observation inventory
# -------------------------------------------------------------------
observation_count = 0
type_counter = Counter()
source_counter = Counter()
source_type_counter = Counter()
code_counter = Counter()
display_name_counter = Counter()
template_counter = Counter()

type_details = defaultdict(lambda: {
    "count": 0,
    "sources": Counter(),
    "units": Counter(),
    "codes": Counter(),
    "display_names": Counter(),
    "templates": Counter(),
    "values": [],
    "timestamps": [],
})

samples = defaultdict(list)
MAX_SAMPLES = 5

# -------------------------------------------------------------------
# HealthKit discovery
# -------------------------------------------------------------------
known_identifiers = [
    "HKQuantityTypeIdentifierHeartRate",
    "HKQuantityTypeIdentifierRestingHeartRate",
    "HKQuantityTypeIdentifierHeartRateVariabilitySDNN",
    "HKQuantityTypeIdentifierHeartRateVariabilityRMSSD",
    "HKQuantityTypeIdentifierOxygenSaturation",
    "HKQuantityTypeIdentifierRespiratoryRate",
    "HKQuantityTypeIdentifierVO2Max",
    "HKQuantityTypeIdentifierStepCount",
    "HKQuantityTypeIdentifierDistanceWalkingRunning",
    "HKQuantityTypeIdentifierDistanceCycling",
    "HKQuantityTypeIdentifierActiveEnergyBurned",
    "HKQuantityTypeIdentifierBasalEnergyBurned",
    "HKQuantityTypeIdentifierAppleExerciseTime",
    "HKQuantityTypeIdentifierAppleStandTime",
    "HKQuantityTypeIdentifierFlightsClimbed",
    "HKQuantityTypeIdentifierBodyMass",
    "HKQuantityTypeIdentifierHeight",
    "HKQuantityTypeIdentifierBodyMassIndex",
    "HKQuantityTypeIdentifierLeanBodyMass",
    "HKQuantityTypeIdentifierBodyFatPercentage",
    "HKQuantityTypeIdentifierWaistCircumference",
    "HKQuantityTypeIdentifierBloodPressureSystolic",
    "HKQuantityTypeIdentifierBloodPressureDiastolic",
    "HKQuantityTypeIdentifierBloodGlucose",
    "HKQuantityTypeIdentifierBodyTemperature",
    "HKQuantityTypeIdentifierDietaryEnergyConsumed",
    "HKQuantityTypeIdentifierDietaryProtein",
    "HKQuantityTypeIdentifierDietaryCarbohydrates",
    "HKQuantityTypeIdentifierDietaryFatTotal",
    "HKQuantityTypeIdentifierDietaryWater",
    "HKCategoryTypeIdentifierSleepAnalysis",
    "HKWorkoutTypeIdentifier",
]

healthkit_hits = Counter()
healthkit_samples = defaultdict(list)
MAX_HK_SAMPLES = 5
HK_PATTERN = re.compile(
    r"HK(?:Quantity|Category|Correlation|Workout|Characteristic|Clinical|Audiogram)"
    r"(?:TypeIdentifier|Type)?[A-Za-z0-9_]+"
)

def scan_healthkit(element):
    values = []
    if element.text:
        values.append(element.text)
    values.extend(str(v) for v in element.attrib.values())

    for value in values:
        for match in HK_PATTERN.findall(value):
            healthkit_hits[match] += 1
            if len(healthkit_samples[match]) < MAX_HK_SAMPLES:
                healthkit_samples[match].append({
                    "tag": local_name(element.tag),
                    "text": element.text.strip() if element.text else None,
                    "attributes": dict(element.attrib),
                })

# -------------------------------------------------------------------
# Scan
# -------------------------------------------------------------------
for element in root.iter():
    scan_healthkit(element)

    if local_name(element.tag) != "observation":
        continue

    observation_count += 1

    type_element = first_descendant(element, "type")
    type_name = (
        type_element.text.strip()
        if type_element is not None and type_element.text
        else "UNKNOWN"
    )

    source_name = text_of(element, "sourceName") or "UNKNOWN"

    code_element = first_descendant(element, "code")
    code = code_element.attrib.get("code") if code_element is not None else None
    code_system = (
        code_element.attrib.get("codeSystem")
        if code_element is not None else None
    )
    code_system_name = (
        code_element.attrib.get("codeSystemName")
        if code_element is not None else None
    )
    display_name = (
        code_element.attrib.get("displayName")
        if code_element is not None else None
    )

    code_key = (code, code_system, code_system_name, display_name)

    templates = [
        x.attrib.get("root")
        for x in descendants(element, "templateId")
        if x.attrib.get("root")
    ]

    # Collect all value representations. Do not assume numeric data.
    value_infos = []
    numeric_value = None
    raw_value = None
    unit = None

    for value_element in descendants(element, "value"):
        info = {
            "text": value_element.text.strip() if value_element.text else None,
            "value": value_element.attrib.get("value"),
            "unit": value_element.attrib.get("unit"),
            "attributes": dict(value_element.attrib),
        }
        value_infos.append(info)

        if raw_value is None and info["value"] is not None:
            raw_value = info["value"]
            unit = info["unit"]

    if raw_value is None:
        for info in value_infos:
            if info["text"] is not None:
                raw_value = info["text"]
                break

    if raw_value is not None:
        try:
            numeric_value = float(raw_value)
        except (ValueError, TypeError):
            pass

    effective = first_descendant(element, "effectiveTime")
    time_value = effective.attrib.get("value") if effective is not None else None
    low = high = None
    if effective is not None:
        for child in effective:
            if local_name(child.tag) == "low":
                low = child.attrib.get("value")
            elif local_name(child.tag) == "high":
                high = child.attrib.get("value")

    timestamp = parse_timestamp(time_value or low or high)

    type_counter[type_name] += 1
    source_counter[source_name] += 1
    source_type_counter[(source_name, type_name)] += 1

    stats = type_details[type_name]
    stats["count"] += 1
    stats["sources"][source_name] += 1
    if unit:
        stats["units"][unit] += 1
    if code:
        stats["codes"][code_key] += 1
    if display_name:
        stats["display_names"][display_name] += 1
    for template in templates:
        stats["templates"][template] += 1
    if numeric_value is not None:
        stats["values"].append(numeric_value)
    if timestamp is not None:
        stats["timestamps"].append(timestamp)

    if len(samples[type_name]) < MAX_SAMPLES:
        samples[type_name].append({
            "source": source_name,
            "code": code,
            "codeSystem": code_system,
            "codeSystemName": code_system_name,
            "displayName": display_name,
            "templates": templates,
            "values": value_infos,
            "effectiveTime": {
                "value": time_value,
                "low": low,
                "high": high,
            },
        })

# -------------------------------------------------------------------
# Output
# -------------------------------------------------------------------
print()
print("=" * 80)
print("CDA XML INVENTORY")
print("=" * 80)
print(f"Root tag:           {local_name(root.tag)}")
print(f"Total XML elements: {sum(tag_counter.values()):,}")
print(f"Observations:       {observation_count:,}")

print()
print("=" * 80)
print("ALL XML TAGS")
print("=" * 80)
for tag, count in tag_counter.most_common():
    print(f"{count:>10,}  {tag}")

print()
print("=" * 80)
print("XML ATTRIBUTES")
print("=" * 80)
for attr, count in attribute_counter.most_common():
    print(f"{count:>10,}  {attr}")

print()
print("=" * 80)
print("HEALTHKIT IDENTIFIERS FOUND ANYWHERE IN CDA")
print("=" * 80)
if not healthkit_hits:
    print("No HealthKit-like identifiers found.")
else:
    for identifier, count in healthkit_hits.most_common():
        print(f"\n{identifier}\n  count: {count:,}")
        for i, sample in enumerate(healthkit_samples[identifier], 1):
            print(f"  sample #{i}")
            print(f"    tag:        {sample['tag']}")
            print(f"    text:       {sample['text']}")
            print(f"    attributes: {sample['attributes']}")

print()
print("=" * 80)
print("KNOWN HEALTHKIT IDENTIFIERS")
print("=" * 80)
for identifier in known_identifiers:
    count = healthkit_hits.get(identifier, 0)
    status = "PRESENT" if count else "ABSENT"
    print(f"{status:>7}  {count:>8,}  {identifier}")

print()
print("=" * 80)
print("ALL OBSERVATION TYPES")
print("=" * 80)
for type_name, count in type_counter.most_common():
    stats = type_details[type_name]
    units = ", ".join(
        f"{u} ({n:,})" for u, n in stats["units"].most_common()
    )
    display_names = ", ".join(
        f"{d} ({n:,})" for d, n in stats["display_names"].most_common()
    )

    print(f"\n{type_name}")
    print(f"  count:        {count:,}")
    print(f"  units:        {units or 'UNKNOWN'}")
    print(f"  displayNames: {display_names or 'UNKNOWN'}")

    if stats["values"]:
        print(f"  min:          {min(stats['values']):.6f}")
        print(f"  max:          {max(stats['values']):.6f}")
    else:
        print("  min:          N/A")
        print("  max:          N/A")

    if stats["timestamps"]:
        print(f"  from:         {min(stats['timestamps']).isoformat()}")
        print(f"  to:           {max(stats['timestamps']).isoformat()}")
    else:
        print("  from:         N/A")
        print("  to:           N/A")

print()
print("=" * 80)
print("HEALTHKIT OBSERVATION TYPES")
print("=" * 80)
hk_types = [t for t in type_counter if t.startswith("HK")]
if hk_types:
    for type_name in sorted(hk_types, key=lambda t: (-type_counter[t], t)):
        stats = type_details[type_name]
        print(f"{type_counter[type_name]:>10,}  {type_name}")
else:
    print("No observation type beginning with HK was found.")

print()
print("=" * 80)
print("SOURCE × TYPE")
print("=" * 80)
current_source = None
for (source, type_name), count in sorted(
    source_type_counter.items(),
    key=lambda item: (item[0][0], -item[1], item[0][1]),
):
    if source != current_source:
        if current_source is not None:
            print()
        print(f"[{source}]")
        current_source = source
    print(f"  {count:>10,}  {type_name}")

print()
print("=" * 80)
print("OBSERVATION SAMPLES")
print("=" * 80)
for type_name in sorted(samples):
    print(f"\n[{type_name}]")
    for i, sample in enumerate(samples[type_name], 1):
        print(f"  #{i}")
        print(f"    source:         {sample['source']}")
        print(f"    code:           {sample['code']}")
        print(f"    codeSystem:     {sample['codeSystem']}")
        print(f"    codeSystemName:  {sample['codeSystemName']}")
        print(f"    displayName:    {sample['displayName']}")
        print(f"    templates:      {sample['templates']}")
        print(f"    values:         {sample['values']}")
        print(f"    effectiveTime:  {sample['effectiveTime']}")

print()
print("=" * 80)
print("DONE")
print("=" * 80)
