"""Print a concise summary from Locust's *_stats.csv output."""
import csv
import sys
from pathlib import Path

if len(sys.argv) != 2:
    raise SystemExit("Usage: python analyze_locust_csv.py <prefix>_stats.csv")

path = Path(sys.argv[1])
if not path.is_file():
    raise SystemExit(f"CSV not found: {path}")

with path.open(newline="", encoding="utf-8-sig") as handle:
    rows = list(csv.DictReader(handle))

rows = [row for row in rows if row.get("Name") != "Aggregated"] or rows
if not rows:
    raise SystemExit("No Locust statistics rows found")

for row in rows:
    if row.get("Name") == "Aggregated":
        selected = row
        break
else:
    selected = rows[-1]

fields = [
    ("Requests", "Request Count"),
    ("Failures", "Failure Count"),
    ("Median latency (ms)", "Median Response Time"),
    ("P95 latency (ms)", "95%"),
    ("P99 latency (ms)", "99%"),
    ("Average latency (ms)", "Average Response Time"),
    ("Average RPS", "Requests/s"),
]
print(f"Locust summary: {path}")
for label, key in fields:
    print(f"{label}: {selected.get(key, 'n/a')}")

try:
    requests = int(selected.get("Request Count", 0))
    failures = int(selected.get("Failure Count", 0))
    print(f"Failure rate (%): {(failures / requests * 100):.2f}" if requests else "Failure rate (%): n/a")
except (TypeError, ValueError):
    print("Failure rate (%): n/a")
