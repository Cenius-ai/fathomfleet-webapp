# Using FathomFleet

Start the tool with `python3 fathomfleet.py`. It prints a banner, a one-line
session summary and the menu:

```
──────────────────────────────────────────────────────────────
  FATHOMFLEET  v1.0.0
  Draft survey worksheet · trim correction lookup · load-line statement
  Metric units only: drafts, measurements and trim in metres; weights in tonnes.
──────────────────────────────────────────────────────────────

  Session: no vessel set · no worksheet yet · 0 tank tables
──────────────────────────────────────────────────────────────
  1) Survey header (vessel, voyage, port, date, surveyor)
  2) Draft survey worksheet (loaded / empty hull)
  3) Import tank table (CSV path or paste)
  4) Trim correction lookup
  5) List tank tables
  6) Load-line statement
  7) Save session
  8) Open session
  0) Exit
──────────────────────────────────────────────────────────────
  Choice:
```

The session line is the populated state: it always tells you which vessel,
which hull condition and how many tank tables are on file. An invalid choice
prints one line (`Error: '9' is not a menu choice — enter 0-8`) and re-prompts
without leaving the tool. `Ctrl-C` or end of input prints
`Interrupted. Exiting FathomFleet.` / `End of input reached. Exiting FathomFleet.`
and returns status 0 with no traceback.

## 1) Survey header

Vessel, port, date and surveyor are required; voyage may be left blank. An
empty required field is refused at the field and re-prompted:

```
Survey header
  Vessel, port, date and surveyor are required; voyage is optional.
  Vessel: MV Kestrel Trader
  Voyage (optional): 14E
  Port: Rotterdam
  Date: 2025-03-11
  Surveyor: A. Okonkwo
  Header saved for MV Kestrel Trader (voyage 14E, Rotterdam, 2025-03-11, A. Okonkwo).
```

## 2) Draft survey worksheet

Choose `loaded` or `empty`, then enter the six drafts (forward, midship and
aft, port and starboard), displacement and the four deductibles. Blank
ballast, bunkers, fresh water and constant default to `0 t`.

```
Draft survey worksheet — loaded hull
──────────────────────────────────────────────────────────────
  Forward mean (FP/FS)  : 8.080 m
  Midship mean (MP/MS)  : 9.010 m
  Aft mean (AP/AS)      : 10.120 m
  Mean of means         : 9.070 m
  Trim                  : +2.040 m by stern
──────────────────────────────────────────────────────────────
  Displacement          : 24,500.000 t
  Ballast               : 3,200.000 t
  Bunkers               : 410.000 t
  Fresh water           : 95.000 t
  Constant              : 120.000 t
  Net                   : 20,675.000 t
──────────────────────────────────────────────────────────────
```

Rules, in one place:

* forward mean `= (FP+FS)/2`, midship mean `= (MP+MS)/2`, aft mean `= (AP+AS)/2`
* mean of means `= (forward + midship + aft)/3`
* trim `= aft mean − forward mean`; positive prints with a `+` and `by stern`,
  negative prints with `-` and `by bow`, exactly level prints `even keel`
* net `= displacement − ballast − bunkers − fresh water − constant`

A bad value is named at the field and the same field is asked again, so the
rest of the worksheet you have already typed is kept:

```
  Forward port draft (m): 31
Error: forward port draft (m) must be between 0 and 30 m (got '31')
  Forward port draft (m): 8.10
```

Drafts are `0–30 m`; displacement and deductibles `0 t` or more.

## 3) Import tank table

Option `1` reads a CSV path, option `2` reads a pasted block that ends on a
blank line. Both go through the same parser:

```
tank,FO1,mode,sound
measurement_m,-0.5,0,0.5
2.0,118.4,118.0,117.6
3.0,176.9,176.4,175.9
```

Accepted:

```
  Reading tank table...
  Added tank table FO1 (mode: sound) — 5 measurement rows × 3 trim columns (-0.5 to 0.5 m); available for lookup.
```

Rejected with one line naming the offending header, row or value — and the
existing tables are untouched:

| Input problem | Message |
|---|---|
| duplicate name (any case) | `Error: tank name 'fo1' already exists as 'FO1' (tank names are case-insensitive)` |
| unsorted trim headers | `Error: tank table 'FO1': trim header 3 (-0.5) must be greater than trim header 2 (0.5)` |
| one trim column | `Error: line 2 must list at least two trim headers after 'measurement_m'` |
| short row | `Error: line 4 has 2 value(s), expected 3 (measurement plus 2 volume(s))` |
| non-numeric cell | `Error: line 4 volume column 2 must be a number at least 0 m3 (got 'abc')` |
| one measurement row | `Error: tank table needs a 'tank' line, a 'measurement_m' line, and at least two measurement rows` |

## 4) Trim correction lookup

Pick a table by name (case-insensitive), then give the measurement and the
trim. The lookup brackets the two nearest trim headers and the two nearest
measurement rows and interpolates in both axes:

```
  Tank table name: FO1
  Measurement (m): 3.5
  Trim (m): 0.25
  Interpolating...

Corrected tank volume
──────────────────────────────────────────────────────────────
  Tank table          : FO1 (mode: sound)
  Measurement         : 3.500 m
  Trim                : +0.250 m
  Corrected volume    : 205.325 m3
──────────────────────────────────────────────────────────────
```

Against the bundled cargo table (`samples/tank_cargo.csv`) the same screen
returns the documented sample result:

```
  Tank table name: Cargo Hold 2
  Measurement (m): 2.25
  Trim (m): -0.25
  Interpolating...

Corrected tank volume
──────────────────────────────────────────────────────────────
  Tank table          : Cargo Hold 2 (mode: sound)
  Measurement         : 2.250 m
  Trim                : -0.250 m
  Corrected volume    : 10.800 m3
──────────────────────────────────────────────────────────────
```

The bundled ullage sample (`samples/tank_ballast.csv`) works the same way with
the reading inverted — volume falls as the ullage grows:

```
  Tank table name: WB1 Port
  Measurement (m): 1.5
  Trim (m): 0.25
  Interpolating...

Corrected tank volume
──────────────────────────────────────────────────────────────
  Tank table          : WB1 Port (mode: ullage)
  Measurement         : 1.500 m
  Trim                : +0.250 m
  Corrected volume    : 149.550 m3
──────────────────────────────────────────────────────────────
```

Nothing is extrapolated. A value outside the table is refused; the failed
field is asked again:

```
  Trim (m): 1.0
Error: trim 1.0 is out of range for tank table 'FO1' (table covers -0.5 to 0.5 m)
```

With no tables imported yet the screen says so and points at option 3.

## 5) List tank tables

```
Tank tables on file
──────────────────────────────────────────────────────────────
  Tank             Mode     Trim range (m)       Measurements (m)   Rows
  FO1              sound    -0.5 to 0.5          2 to 6             5
  DO Service       ullage   -1 to 1              1 to 5             5
──────────────────────────────────────────────────────────────
```

## 6) Load-line statement

A fixed-width plain-text block, printed to the terminal for copy:

```
──────────────────────────────────────────────────────────────
  FATHOMFLEET — DRAFT SURVEY LOAD-LINE STATEMENT
──────────────────────────────────────────────────────────────
  Vessel            : MV Kestrel Trader
  Voyage            : 14E
  Port              : Rotterdam
  Date              : 2025-03-11
  Surveyor          : A. Okonkwo
──────────────────────────────────────────────────────────────
  Hull condition    : loaded
  Forward mean      : 8.080 m
  Midship mean      : 9.010 m
  Aft mean          : 10.120 m
  Mean of means     : 9.070 m
  Trim              : +2.040 m by stern
──────────────────────────────────────────────────────────────
  Displacement      : 24,500.000 t
  Ballast           : 3,200.000 t
  Bunkers           : 410.000 t
  Fresh water       : 95.000 t
  Constant          : 120.000 t
  Net               : 20,675.000 t
──────────────────────────────────────────────────────────────
  Tank tables       : FO1 (sound), DO Service (ullage)
──────────────────────────────────────────────────────────────
```

The statement reflects the current in-memory session only. With no worksheet
it prints `Error: Complete the draft survey worksheet before printing the
statement (menu option 2).`; with a worksheet but an unfinished header it
names the missing fields.

## 7) and 8) Save and open a session

`7)` writes the session as JSON to any path (parent directories are created,
the file is replaced atomically):

```json
{
  "schema_version": 1,
  "header": { "vessel": "MV Kestrel Trader", "voyage": "14E", … },
  "hull_condition": { "kind": "loaded", "forward_port": 8.1, … },
  "tank_tables": [ { "name": "FO1", "mode": "sound", … } ]
}
```

Numbers are stored at full precision — display rounding happens only when a
value is printed. `computed_net_t` is written for readability and recomputed
on load, never trusted from the file.

`8)` parses and validates the whole file into fresh objects and replaces the
current session only after everything checks out. Missing files, unreadable
files, bad JSON and schema problems each print one line and leave the session
exactly as it was:

```
  Open session from path: notes/corrupt.json
  Reading session...
Error: session file is missing required field 'hull_condition'
```

Other refusals in the same one-line style: `field 'hull_condition.aft_port'
must be a number (got 'ten')`, `unsupported schema_version 7 (this build reads
version 1)`, `duplicate tank name 'fo1' in session (already stored as 'FO1')`,
`session file 'x.json' is not valid JSON (line 1: …)`.

## Scripting a session

The menu is fed from a file with `--script`, and `--echo-input` echoes each
line so the transcript reads like a typed session:

```bash
python3 fathomfleet.py --script examples/walkthrough.txt --echo-input
python3 fathomfleet.py --script examples/walkthrough-reopen.txt --echo-input
```

`bash demo.sh` runs a complete session over the two bundled sample tables
(header → worksheet → `samples/tank_cargo.csv` import → pasted ullage
`WB1 Port` table → lookups → list → statement → save) and then reopens the saved file in
a fresh process, all in a temporary directory.
