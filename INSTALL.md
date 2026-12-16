# Installing and running FathomFleet

FathomFleet is one Python file with no third-party dependencies. The whole
install is: make sure Python 3.10+ is present, then run `install.sh`, which
verifies the interpreter, resolves the (empty) requirement list and proves the
module imports. Everything is non-interactive and exits on its own.

## Prerequisites (system level)

| Requirement | Notes |
|---|---|
| Python 3.10 or newer | `python3 --version`. Developed and tested on CPython 3.11. |
| A UTF-8 terminal | Box-drawing rules fall back to ASCII automatically when the terminal cannot encode them. |

No compilers, no system libraries, no database, no service, no network access
is needed. FathomFleet deliberately installs nothing system-wide, and
`install.sh` never calls `sudo`, `apt-get`, `apk`, `yum` or `brew`.

## Package manager

None. There is nothing to install from a registry: `requirements.txt` at the
project root is intentionally empty, and the test runner is the standard
library's `unittest`. `install.sh` runs `pip install -r requirements.txt` only
so the dependency contract stays explicit.

## Step 1 — run the setup script

```bash
cd fathomfleet
bash install.sh
```

What it does, in order:

1. checks that `python3` exists and is at least 3.10;
2. refreshes pip tooling and resolves `requirements.txt` (a no-op — offline
   runs are tolerated because there are no packages to fetch);
3. imports `fathomfleet` as a self-check, so a broken runtime file fails
   loudly here rather than at first use.

It prints `FathomFleet 1.0.0 is ready.` and **exits**. It does not start a
server and does not sit in the foreground.

## Step 2 — load the bundled sample data (optional)

There is no database to seed. Two sample tank measurement tables ship as text
files in `samples/`:

```
samples/tank_cargo.csv      Cargo Hold 2, sound mode, trim -0.5 to 0.5 m
samples/tank_ballast.csv    WB1 Port, ullage mode, trim -1.0 to 1.0 m
```

Import them from the menu (`3) Import tank table` → `1` for a CSV path). With
`tank_cargo.csv` imported, a lookup at measurement `2.25 m` and trim `-0.25 m`
returns `10.800 m3`; with `tank_ballast.csv` imported (ullage mode), a lookup
at ullage `1.5 m` and trim `0.25 m` returns `149.550 m3`.

Two further sample tables used by the scripted walks live in `examples/`:

```
examples/tank_fo1_sound.csv     FO1, sound mode, trim -0.5 to 0.5 m
examples/tank_do_ullage.csv     DO Service, ullage mode, trim -1.0 to 1.0 m
```

Run the scripted walkthrough, which imports the sample tables and exercises
the whole tool:

```bash
bash demo.sh
```

## Step 3 — run FathomFleet

```bash
python3 fathomfleet.py
```

That starts the interactive menu on the current in-memory session (empty until
you enter a worksheet or open a saved session). No environment variables, no
`.env`, no ports and no configuration files are read.

Non-interactive alternatives:

```bash
python3 fathomfleet.py --script examples/walkthrough.txt --echo-input
python3 fathomfleet.py --help
python3 fathomfleet.py --version
```

`--script` feeds menu choices from a file; `--echo-input` echoes each line so
the transcript reads like a typed session; `--no-color` disables ANSI colour
(also honoured: the `NO_COLOR` environment variable).

## Step 4 — run the tests

```bash
python3 -m unittest tests/test_fathomfleet.py
```

89 tests, standard library only, no network, no fixtures outside the
repository. They cover the worksheet arithmetic, the signed trim convention,
the tank table parser and its validation errors, bilinear interpolation and
range errors, the fixed-width statement, JSON session save/open (including
corrupt-file retention of the current session), and the clean Ctrl-C / EOF
exit path of the menu loop.

## Troubleshooting

| Symptom | Cause and fix |
|---|---|
| `python3: command not found` | Python is not on `PATH`. Install Python 3.10+ with your system's package manager (this is a prerequisite, not something `install.sh` does). |
| `FathomFleet needs Python 3.10 or newer` | The `python3` on `PATH` is too old. Point `PATH` at a 3.10+ interpreter. |
| `Error: cannot read CSV file '…': no such file` | The import prompt takes a path relative to the directory you started the tool in. |
| `Error: tank table 'FO1': trim header 3 …` | Trim headers must be numeric, strictly increasing, and between −30 and 30 m. |
| Colours look wrong in a log file | Use `--no-color`, or set `NO_COLOR=1`. Colour is off automatically when output is not a terminal. |
