#!/usr/bin/env bash
# FathomFleet end-to-end demonstration, fully non-interactive.
# Drives the real menu loop with a scripted session over the two bundled
# sample tank tables (samples/tank_cargo.csv, sound mode, imported from a CSV
# path; samples/tank_ballast.csv, ullage mode, pasted in), then reopens the
# saved session file in a second process to prove persistence.
set -euo pipefail
cd "$(dirname "$0")"

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT

SESSION_FILE="$WORK/kestrel-14e-session.json"
FIRST_RUN="$WORK/first-run.txt"
SECOND_RUN="$WORK/second-run.txt"

cat >"$FIRST_RUN" <<SCRIPT
1
MV Kestrel Trader
14E
Rotterdam
2025-03-11
A. Okonkwo
2
loaded
8.10
8.06
9.02
9.00
10.14
10.10
24500
3200
410
95
120
3
1
samples/tank_cargo.csv
3
2
tank,WB1 Port,mode,ullage
measurement_m,-1.0,-0.5,0,0.5,1.0
0.5,266.2,264.9,263.6,262.3,261.0
1.0,208.5,207.4,206.3,205.2,204.1
1.5,151.8,150.9,150.0,149.1,148.2
2.0,96.4,95.7,95.0,94.3,93.6
2.5,42.1,41.6,41.2,40.8,40.3

4
Cargo Hold 2
2.25
-0.25
4
wb1 port
1.5
0.25
5
6
7
$SESSION_FILE
0
SCRIPT

cat >"$SECOND_RUN" <<SCRIPT
8
$SESSION_FILE
6
5
0
SCRIPT

echo "== FathomFleet $(python3 fathomfleet.py --version) =="
echo
echo "== 1/3  draft survey: header, worksheet, sample tank tables, lookups, statement, save =="
python3 fathomfleet.py --script "$FIRST_RUN" --echo-input --no-color
echo
echo "== 2/3  reopen the saved session in a fresh process =="
python3 fathomfleet.py --script "$SECOND_RUN" --echo-input --no-color
echo
echo "== 3/3  session file written to the save path =="
python3 - "$SESSION_FILE" <<'PY'
import json
import sys

payload = json.load(open(sys.argv[1], encoding="utf-8"))
print("  schema_version :", payload["schema_version"])
print("  header keys    :", ", ".join(payload["header"]))
hc = payload["hull_condition"]
print("  hull condition :", hc["kind"], "displacement", hc["displacement_t"], "t, net", hc["computed_net_t"], "t")
for table in payload["tank_tables"]:
    print(
        f"  tank table     : {table['name']} ({table['mode']}) "
        f"{len(table['measurements_m'])} rows x {len(table['trim_headers_m'])} trim columns"
    )
PY
echo
echo "FathomFleet demo complete."
