#!/usr/bin/env bash
# FathomFleet setup: verify the interpreter, resolve the (empty) dependency
# list, and prove the module imports.  It installs nothing system-wide, starts
# no service, and exits so you can start the tool yourself.
set -euo pipefail
cd "$(dirname "$0")"

echo "== FathomFleet setup =="

if ! command -v python3 >/dev/null 2>&1; then
  echo "Error: python3 was not found on PATH. Install Python 3.10 or newer (see INSTALL.md)." >&2
  exit 1
fi

python3 - <<'PY'
import sys

if sys.version_info < (3, 10):
    sys.stderr.write(
        "Error: FathomFleet needs Python 3.10 or newer "
        f"(this interpreter is {sys.version.split()[0]}).\n"
    )
    raise SystemExit(1)
print(f"python3 {sys.version.split()[0]} — ok")
PY

if python3 -m pip --version >/dev/null 2>&1; then
  # Keep packaging tooling current, then resolve requirements.txt.  FathomFleet
  # has no third-party dependencies, so an offline sandbox can skip the
  # tooling refresh without breaking anything.
  python3 -m pip install --disable-pip-version-check --timeout 10 --retries 1 \
    --upgrade pip setuptools wheel >/dev/null \
    || echo "note: pip tooling refresh skipped (offline); no third-party packages are needed"
  python3 -m pip install -r requirements.txt
else
  echo "note: pip is not available; FathomFleet needs no third-party packages"
fi

# Cheap import self-check: catches a broken runtime file at install time.
python3 -c "import fathomfleet"

echo
echo "$(python3 fathomfleet.py --version) is ready."
echo "Start it with:  python3 fathomfleet.py"
echo "Recorded demo:  bash demo.sh"
echo "Tests:          python3 -m unittest tests/test_fathomfleet.py"
