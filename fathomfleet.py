#!/usr/bin/env python3
"""FathomFleet — draft survey worksheet CLI for loaded and empty hulls.

Single-file, standard-library-only command line tool for marine draft
surveyors.  It keeps one in-memory survey session (header, hull condition,
imported tank measurement tables) and offers:

  1. Survey header        (vessel, voyage, port, date, surveyor)
  2. Draft survey worksheet for a loaded or empty hull
  3. Tank measurement table import (CSV path or pasted block)
  4. Bilinear trim correction lookup over an imported table
  5. Tank table list
  6. Copyable fixed-width load-line statement
  7. Session save to a local JSON file (full precision, atomic)
  8. Session open from a local JSON file (validated, atomic replace)
  0. Exit

Metric units only: metres for drafts, measurements and trim, tonnes for
weights, cubic metres for tank volumes.
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import os
import sys
import tempfile
from bisect import bisect_right
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Optional, Sequence

__version__ = "1.0.0"
PROGRAM = "FathomFleet"
SCHEMA_VERSION = 1

# --------------------------------------------------------------------------
# Documented bounds (F6).  Metric only.
# --------------------------------------------------------------------------
DRAFT_MIN_M = 0.0
DRAFT_MAX_M = 30.0
TRIM_MIN_M = -30.0
TRIM_MAX_M = 30.0
WEIGHT_MIN_T = 0.0
MEASUREMENT_MIN_M = 0.0
VOLUME_MIN_M3 = 0.0

HULL_KINDS = ("loaded", "empty")
TANK_MODES = ("sound", "ullage")

TRIM_EPSILON_M = 1e-9
STATEMENT_WIDTH = 62

# --------------------------------------------------------------------------
# Committed design direction: calm-precise, terminal dark, one accent
# (oklch(0.58 0.12 162) == #1a9064).  ANSI truecolor, TTY only, NO_COLOR
# honoured.  Colour is never the only signal: every colour carries a word.
# --------------------------------------------------------------------------
ACCENT_HEX = "#1a9064"
THEME = {
    "accent": ACCENT_HEX,
    "text": "#e7edea",
    "muted": "#93a39d",
    "danger": "#e08a7a",
    "rule": "#4a5a55",
}


class SurveyError(Exception):
    """A user-facing, one-line validation or input error."""


# --------------------------------------------------------------------------
# Small terminal helpers
# --------------------------------------------------------------------------
class Colorizer:
    """Truecolor wrapper that stays silent when colour is not wanted."""

    def __init__(self, enabled: bool) -> None:
        self.enabled = enabled

    def _wrap(self, text: str, hex_color: str) -> str:
        if not self.enabled:
            return text
        red = int(hex_color[1:3], 16)
        green = int(hex_color[3:5], 16)
        blue = int(hex_color[5:7], 16)
        return f"\x1b[38;2;{red};{green};{blue}m{text}\x1b[0m"

    def accent(self, text: str) -> str:
        return self._wrap(text, THEME["accent"])

    def muted(self, text: str) -> str:
        return self._wrap(text, THEME["muted"])

    def danger(self, text: str) -> str:
        return self._wrap(text, THEME["danger"])

    def rule(self, text: str) -> str:
        return self._wrap(text, THEME["rule"])


def stream_supports_unicode(stream: Any) -> bool:
    encoding = getattr(stream, "encoding", None) or "utf-8"
    try:
        "─│".encode(encoding)
    except (UnicodeEncodeError, LookupError):
        return False
    return True


def color_should_enable(stream: Any, disabled: bool) -> bool:
    if disabled:
        return False
    if os.environ.get("NO_COLOR"):
        return False
    if os.environ.get("FORCE_COLOR"):
        return True
    isatty = getattr(stream, "isatty", None)
    return bool(isatty()) if callable(isatty) else False


def rule_line(width: int = STATEMENT_WIDTH, unicode_ok: bool = True) -> str:
    return ("─" if unicode_ok else "-") * width


def fmt_number(value: float) -> str:
    """Display rounding only; stored values keep full precision."""
    return f"{value:,.3f}"


def fmt_signed(value: float) -> str:
    return f"{value:+,.3f}"


def describe(value: Any) -> str:
    if isinstance(value, str):
        return f"'{value}'"
    if value is None:
        return "nothing"
    return repr(value)


def range_text(minimum: Optional[float], maximum: Optional[float], unit: str) -> str:
    suffix = f" {unit}" if unit else ""
    if minimum is not None and maximum is not None:
        return f"between {minimum:g} and {maximum:g}{suffix}"
    if minimum is not None:
        return f"at least {minimum:g}{suffix}"
    if maximum is not None:
        return f"at most {maximum:g}{suffix}"
    return "a finite number"


def parse_number(
    raw: str,
    field_name: str,
    *,
    minimum: Optional[float] = None,
    maximum: Optional[float] = None,
    default: Optional[float] = None,
    unit: str = "",
) -> float:
    """Parse one numeric field, raising a one-line error naming the field."""
    text = raw.strip()
    if text == "":
        if default is not None:
            return float(default)
        raise SurveyError(
            f"{field_name} is required and must be {range_text(minimum, maximum, unit)}"
        )
    try:
        value = float(text)
    except ValueError:
        raise SurveyError(
            f"{field_name} must be a number {range_text(minimum, maximum, unit)} (got '{text}')"
        ) from None
    if not math.isfinite(value):
        raise SurveyError(f"{field_name} must be a finite number (got '{text}')")
    if minimum is not None and value < minimum:
        raise SurveyError(
            f"{field_name} must be {range_text(minimum, maximum, unit)} (got '{text}')"
        )
    if maximum is not None and value > maximum:
        raise SurveyError(
            f"{field_name} must be {range_text(minimum, maximum, unit)} (got '{text}')"
        )
    return value


def coerce_number(
    value: Any,
    field_name: str,
    *,
    minimum: Optional[float] = None,
    maximum: Optional[float] = None,
    unit: str = "",
) -> float:
    """Strict numeric coercion used when loading session files."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise SurveyError(
            f"field '{field_name}' must be a number (got {describe(value)})"
        )
    number = float(value)
    if not math.isfinite(number):
        raise SurveyError(f"field '{field_name}' must be a finite number")
    if minimum is not None and number < minimum:
        raise SurveyError(f"field '{field_name}' must be at least {minimum:g}{' ' + unit if unit else ''}")
    if maximum is not None and number > maximum:
        raise SurveyError(f"field '{field_name}' must be at most {maximum:g}{' ' + unit if unit else ''}")
    return number


# --------------------------------------------------------------------------
# Data model
# --------------------------------------------------------------------------
@dataclass
class SurveyHeader:
    vessel: str = ""
    voyage: str = ""
    port: str = ""
    date: str = ""
    surveyor: str = ""

    def missing_required_fields(self) -> list[str]:
        required = ("vessel", "port", "date", "surveyor")
        return [name for name in required if not getattr(self, name).strip()]

    def is_blank(self) -> bool:
        return not any(
            getattr(self, name).strip()
            for name in ("vessel", "voyage", "port", "date", "surveyor")
        )


@dataclass
class HullCondition:
    kind: str = "loaded"
    forward_port: float = 0.0
    forward_starboard: float = 0.0
    midship_port: float = 0.0
    midship_starboard: float = 0.0
    aft_port: float = 0.0
    aft_starboard: float = 0.0
    displacement_t: float = 0.0
    ballast_t: float = 0.0
    bunkers_t: float = 0.0
    fresh_water_t: float = 0.0
    constant_t: float = 0.0
    computed_net_t: float = 0.0

    def __post_init__(self) -> None:
        values = (
            self.displacement_t,
            self.ballast_t,
            self.bunkers_t,
            self.fresh_water_t,
            self.constant_t,
        )
        if all(
            not isinstance(value, bool) and isinstance(value, (int, float))
            for value in values
        ):
            self.recompute_net()

    def recompute_net(self) -> float:
        """Net is always derived, never trusted from a file."""
        self.computed_net_t = (
            self.displacement_t
            - self.ballast_t
            - self.bunkers_t
            - self.fresh_water_t
            - self.constant_t
        )
        return self.computed_net_t


@dataclass(frozen=True)
class HullMeans:
    forward_m: float
    midship_m: float
    aft_m: float
    mean_of_means_m: float
    trim_m: float

    @property
    def trim_label(self) -> str:
        if self.trim_m > TRIM_EPSILON_M:
            return "by stern"
        if self.trim_m < -TRIM_EPSILON_M:
            return "by bow"
        return "even keel"

    @property
    def trim_text(self) -> str:
        return f"{fmt_signed(self.trim_m)} m {self.trim_label}"


@dataclass
class TankTable:
    name: str
    mode: str
    trim_headers_m: list[float]
    measurements_m: list[float]
    volumes_m3: list[list[float]]

    @property
    def trim_span(self) -> tuple[float, float]:
        return self.trim_headers_m[0], self.trim_headers_m[-1]

    @property
    def measurement_span(self) -> tuple[float, float]:
        return self.measurements_m[0], self.measurements_m[-1]


@dataclass
class Session:
    schema_version: int = SCHEMA_VERSION
    header: SurveyHeader = field(default_factory=SurveyHeader)
    hull_condition: Optional[HullCondition] = None
    tank_tables: list[TankTable] = field(default_factory=list)

    def find_table(self, name: str) -> Optional[TankTable]:
        wanted = name.strip().lower()
        for table in self.tank_tables:
            if table.name.strip().lower() == wanted:
                return table
        return None

    def add_table(self, table: TankTable) -> TankTable:
        existing = self.find_table(table.name)
        if existing is not None:
            raise SurveyError(
                f"tank name '{table.name}' already exists as '{existing.name}' "
                "(tank names are case-insensitive)"
            )
        self.tank_tables.append(table)
        return table

    def summary(self) -> str:
        parts = []
        if self.header.vessel.strip():
            parts.append(self.header.vessel.strip())
        else:
            parts.append("no vessel set")
        if self.hull_condition is None:
            parts.append("no worksheet yet")
        else:
            parts.append(f"{self.hull_condition.kind} hull")
        count = len(self.tank_tables)
        parts.append(f"{count} tank table{'' if count == 1 else 's'}")
        return " · ".join(parts)


# --------------------------------------------------------------------------
# Calculations
# --------------------------------------------------------------------------
def hull_means(hc: HullCondition) -> HullMeans:
    forward = (hc.forward_port + hc.forward_starboard) / 2.0
    midship = (hc.midship_port + hc.midship_starboard) / 2.0
    aft = (hc.aft_port + hc.aft_starboard) / 2.0
    mean_of_means = (forward + midship + aft) / 3.0
    trim = aft - forward
    return HullMeans(forward, midship, aft, mean_of_means, trim)


def compute_net_t(hc: HullCondition) -> float:
    return (
        hc.displacement_t
        - hc.ballast_t
        - hc.bunkers_t
        - hc.fresh_water_t
        - hc.constant_t
    )


# --------------------------------------------------------------------------
# Validation
# --------------------------------------------------------------------------
HULL_NUMERIC_FIELDS: tuple[tuple[str, float, float, str], ...] = (
    ("forward_port", DRAFT_MIN_M, DRAFT_MAX_M, "m"),
    ("forward_starboard", DRAFT_MIN_M, DRAFT_MAX_M, "m"),
    ("midship_port", DRAFT_MIN_M, DRAFT_MAX_M, "m"),
    ("midship_starboard", DRAFT_MIN_M, DRAFT_MAX_M, "m"),
    ("aft_port", DRAFT_MIN_M, DRAFT_MAX_M, "m"),
    ("aft_starboard", DRAFT_MIN_M, DRAFT_MAX_M, "m"),
    ("displacement_t", WEIGHT_MIN_T, math.inf, "t"),
    ("ballast_t", WEIGHT_MIN_T, math.inf, "t"),
    ("bunkers_t", WEIGHT_MIN_T, math.inf, "t"),
    ("fresh_water_t", WEIGHT_MIN_T, math.inf, "t"),
    ("constant_t", WEIGHT_MIN_T, math.inf, "t"),
)


def validate_hull_condition(hc: HullCondition) -> HullCondition:
    if hc.kind not in HULL_KINDS:
        raise SurveyError(
            f"hull condition kind must be 'loaded' or 'empty' (got {describe(hc.kind)})"
        )
    for name, minimum, maximum, unit in HULL_NUMERIC_FIELDS:
        value = getattr(hc, name)
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise SurveyError(f"field '{name}' must be a number (got {describe(value)})")
        number = float(value)
        if not math.isfinite(number):
            raise SurveyError(f"field '{name}' must be a finite number")
        if number < minimum:
            raise SurveyError(f"field '{name}' must be at least {minimum:g} {unit}")
        if maximum is not None and number > maximum:
            raise SurveyError(f"field '{name}' must be at most {maximum:g} {unit}")
    hc.recompute_net()
    return hc


def validate_header(header: SurveyHeader) -> SurveyHeader:
    missing = header.missing_required_fields()
    if missing:
        raise SurveyError(
            "header field(s) cannot be empty: " + ", ".join(missing)
        )
    return header


def validate_tank_table(table: TankTable) -> TankTable:
    label = table.name.strip() or "<unnamed>"
    if not table.name.strip():
        raise SurveyError("tank table name cannot be empty")
    mode = str(table.mode).strip().lower()
    if mode not in TANK_MODES:
        raise SurveyError(
            f"tank table '{label}': mode must be 'sound' or 'ullage' (got {describe(table.mode)})"
        )
    table.mode = mode

    trims = table.trim_headers_m
    if not isinstance(trims, list) or len(trims) < 2:
        raise SurveyError(
            f"tank table '{label}': at least two trim headers are required"
        )
    previous: Optional[float] = None
    for index, value in enumerate(trims, start=1):
        number = coerce_number(
            value,
            f"tank table '{label}' trim header {index}",
            minimum=TRIM_MIN_M,
            maximum=TRIM_MAX_M,
            unit="m",
        )
        trims[index - 1] = number
        if previous is not None and number <= previous:
            raise SurveyError(
                f"tank table '{label}': trim header {index} ({number:g}) must be "
                f"greater than trim header {index - 1} ({previous:g})"
            )
        previous = number

    rows = table.measurements_m
    if not isinstance(rows, list) or len(rows) < 2:
        raise SurveyError(
            f"tank table '{label}': at least two measurement rows are required"
        )
    previous = None
    for index, value in enumerate(rows, start=1):
        number = coerce_number(
            value,
            f"tank table '{label}' measurement row {index}",
            minimum=MEASUREMENT_MIN_M,
            unit="m",
        )
        rows[index - 1] = number
        if previous is not None and number <= previous:
            raise SurveyError(
                f"tank table '{label}': measurement row {index} ({number:g}) must be "
                f"greater than measurement row {index - 1} ({previous:g})"
            )
        previous = number

    volumes = table.volumes_m3
    if not isinstance(volumes, list) or len(volumes) != len(rows):
        raise SurveyError(
            f"tank table '{label}': expected {len(rows)} volume rows, "
            f"found {len(volumes) if isinstance(volumes, list) else 'none'}"
        )
    for row_index, row in enumerate(volumes, start=1):
        if not isinstance(row, list):
            raise SurveyError(
                f"tank table '{label}': measurement row {row_index} is not a list of volumes"
            )
        if len(row) != len(trims):
            raise SurveyError(
                f"tank table '{label}': measurement row {row_index} has "
                f"{len(row)} volume(s), expected {len(trims)}"
            )
        for column_index, value in enumerate(row, start=1):
            number = coerce_number(
                value,
                f"tank table '{label}' row {row_index} volume column {column_index}",
                minimum=VOLUME_MIN_M3,
                unit="m3",
            )
            row[column_index - 1] = number
    return table


def validate_session(session: Session) -> Session:
    if session.hull_condition is not None:
        validate_hull_condition(session.hull_condition)
    seen: dict[str, str] = {}
    for table in session.tank_tables:
        validate_tank_table(table)
        key = table.name.strip().lower()
        if key in seen:
            raise SurveyError(
                f"duplicate tank name '{table.name}' in session "
                f"(already stored as '{seen[key]}')"
            )
        seen[key] = table.name
    return session


# --------------------------------------------------------------------------
# Tank table parsing (F2): one parser for CSV files and pasted blocks
# --------------------------------------------------------------------------
def _split_row(line: str) -> list[str]:
    try:
        cells = next(csv.reader([line]))
    except csv.Error as exc:
        raise SurveyError(f"cannot read row: {exc}") from None
    return [cell.strip() for cell in cells]


def _numbered_lines(text: str) -> list[tuple[int, str]]:
    numbered: list[tuple[int, str]] = []
    for index, raw in enumerate(text.splitlines(), start=1):
        stripped = raw.strip()
        if stripped:
            numbered.append((index, stripped))
    return numbered


def parse_tank_table(text: str) -> TankTable:
    """Parse one typed tank measurement table.

    Line 1: tank,<name>,mode,<sound|ullage>
    Line 2: measurement_m,<trim1>,<trim2>,...
    Rows  : <measurement>,<vol1>,<vol2>,...
    """
    lines = _numbered_lines(text)
    if not lines:
        raise SurveyError("tank table is empty; expected the 'tank,<name>,mode,<sound|ullage>' header")
    if len(lines) < 4:
        raise SurveyError(
            "tank table needs a 'tank' line, a 'measurement_m' line, and at least two measurement rows"
        )

    header_line_no, header_line = lines[0]
    header_cells = _split_row(header_line)
    if header_cells[0].lower() != "tank":
        raise SurveyError(
            f"line {header_line_no} header '{header_cells[0]}' must be 'tank'"
        )
    if len(header_cells) != 4:
        raise SurveyError(
            f"line {header_line_no} must read 'tank,<name>,mode,<sound|ullage>' "
            f"({len(header_cells)} field(s) found)"
        )
    name = header_cells[1]
    if not name:
        raise SurveyError(f"line {header_line_no} tank name is empty")
    if header_cells[2].lower() != "mode":
        raise SurveyError(
            f"line {header_line_no} header '{header_cells[2]}' must be 'mode'"
        )
    mode = header_cells[3].lower()
    if mode not in TANK_MODES:
        raise SurveyError(
            f"line {header_line_no} mode '{header_cells[3]}' must be 'sound' or 'ullage'"
        )

    trim_line_no, trim_line = lines[1]
    trim_cells = _split_row(trim_line)
    if trim_cells[0].lower() != "measurement_m":
        raise SurveyError(
            f"line {trim_line_no} header '{trim_cells[0]}' must be 'measurement_m'"
        )
    if len(trim_cells) < 3:
        raise SurveyError(
            f"line {trim_line_no} must list at least two trim headers after 'measurement_m'"
        )
    trim_headers: list[float] = []
    for column, cell in enumerate(trim_cells[1:], start=1):
        trim_headers.append(
            parse_number(
                cell,
                f"line {trim_line_no} trim header {column}",
                minimum=TRIM_MIN_M,
                maximum=TRIM_MAX_M,
                unit="m",
            )
        )

    measurements: list[float] = []
    volumes: list[list[float]] = []
    expected_cells = len(trim_headers) + 1
    for line_no, line in lines[2:]:
        cells = _split_row(line)
        if len(cells) != expected_cells:
            raise SurveyError(
                f"line {line_no} has {len(cells)} value(s), expected {expected_cells} "
                f"(measurement plus {len(trim_headers)} volume(s))"
            )
        measurements.append(
            parse_number(
                cells[0],
                f"line {line_no} measurement",
                minimum=MEASUREMENT_MIN_M,
                unit="m",
            )
        )
        row: list[float] = []
        for column, cell in enumerate(cells[1:], start=1):
            row.append(
                parse_number(
                    cell,
                    f"line {line_no} volume column {column}",
                    minimum=VOLUME_MIN_M3,
                    unit="m3",
                )
            )
        volumes.append(row)

    table = TankTable(
        name=name,
        mode=mode,
        trim_headers_m=trim_headers,
        measurements_m=measurements,
        volumes_m3=volumes,
    )
    return validate_tank_table(table)


def read_tank_table_file(path_text: str) -> TankTable:
    if not path_text.strip():
        raise SurveyError("CSV path cannot be empty")
    path = Path(path_text.strip()).expanduser()
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        raise SurveyError(f"cannot read CSV file '{path}': no such file") from None
    except IsADirectoryError:
        raise SurveyError(f"cannot read CSV file '{path}': it is a directory") from None
    except OSError as exc:
        raise SurveyError(f"cannot read CSV file '{path}': {exc.strerror or exc}") from None
    except UnicodeDecodeError:
        raise SurveyError(f"cannot read CSV file '{path}': not UTF-8 text") from None
    return parse_tank_table(text)


# --------------------------------------------------------------------------
# Bilinear interpolation (F3)
# --------------------------------------------------------------------------
@dataclass(frozen=True)
class LookupResult:
    table_name: str
    mode: str
    measurement_m: float
    trim_m: float
    volume_m3: float

    def lines(self) -> list[str]:
        return [
            f"  Tank table          : {self.table_name} (mode: {self.mode})",
            f"  Measurement         : {fmt_number(self.measurement_m)} m",
            f"  Trim                : {fmt_signed(self.trim_m)} m",
            f"  Corrected volume    : {fmt_number(self.volume_m3)} m3",
        ]


def _bracket(
    values: Sequence[float],
    target: float,
    *,
    what: str,
    table_name: str,
    unit: str,
    display: str,
) -> tuple[int, float]:
    low, high = values[0], values[-1]
    if target < low or target > high:
        raise SurveyError(
            f"{what} {display} is out of range for tank table '{table_name}' "
            f"(table covers {low:g} to {high:g} {unit})"
        )
    index = bisect_right(values, target) - 1
    if index >= len(values) - 1:
        index = len(values) - 2
    lower, upper = values[index], values[index + 1]
    fraction = 0.0 if upper == lower else (target - lower) / (upper - lower)
    return index, fraction


def interpolate_volume(
    table: TankTable,
    measurement_m: float,
    trim_m: float,
    *,
    measurement_display: Optional[str] = None,
    trim_display: Optional[str] = None,
) -> LookupResult:
    """Bilinearly interpolate a corrected volume; never extrapolates."""
    row_index, row_fraction = _bracket(
        table.measurements_m,
        measurement_m,
        what="measurement",
        table_name=table.name,
        unit="m",
        display=measurement_display or f"{measurement_m:g}",
    )
    column_index, column_fraction = _bracket(
        table.trim_headers_m,
        trim_m,
        what="trim",
        table_name=table.name,
        unit="m",
        display=trim_display or f"{trim_m:g}",
    )
    v00 = table.volumes_m3[row_index][column_index]
    v01 = table.volumes_m3[row_index][column_index + 1]
    v10 = table.volumes_m3[row_index + 1][column_index]
    v11 = table.volumes_m3[row_index + 1][column_index + 1]
    lower_row = v00 + (v01 - v00) * column_fraction
    upper_row = v10 + (v11 - v10) * column_fraction
    volume = lower_row + (upper_row - lower_row) * row_fraction
    return LookupResult(
        table_name=table.name,
        mode=table.mode,
        measurement_m=measurement_m,
        trim_m=trim_m,
        volume_m3=volume,
    )


# --------------------------------------------------------------------------
# Load-line statement (F4)
# --------------------------------------------------------------------------
def statement_problems(session: Session) -> list[str]:
    problems: list[str] = []
    if session.hull_condition is None:
        problems.append(
            "Complete the draft survey worksheet before printing the statement (menu option 2)."
        )
    missing = session.header.missing_required_fields()
    if missing:
        problems.append(
            "Complete the survey header before printing the statement — missing: "
            + ", ".join(missing)
            + " (menu option 1)."
        )
    return problems


def render_statement(session: Session, *, unicode_ok: bool = True) -> str:
    problems = statement_problems(session)
    if problems:
        raise SurveyError(problems[0])
    hc = session.hull_condition
    assert hc is not None
    means = hull_means(hc)
    rule = rule_line(STATEMENT_WIDTH, unicode_ok)
    lines = [rule]
    lines.append(f"  {PROGRAM.upper()} — DRAFT SURVEY LOAD-LINE STATEMENT")
    lines.append(rule)
    lines.extend(
        [
            f"  {'Vessel':<18}: {session.header.vessel.strip()}",
            f"  {'Voyage':<18}: {session.header.voyage.strip() or '-'}",
            f"  {'Port':<18}: {session.header.port.strip()}",
            f"  {'Date':<18}: {session.header.date.strip()}",
            f"  {'Surveyor':<18}: {session.header.surveyor.strip()}",
            rule,
            f"  {'Hull condition':<18}: {hc.kind}",
            f"  {'Forward mean':<18}: {fmt_number(means.forward_m)} m",
            f"  {'Midship mean':<18}: {fmt_number(means.midship_m)} m",
            f"  {'Aft mean':<18}: {fmt_number(means.aft_m)} m",
            f"  {'Mean of means':<18}: {fmt_number(means.mean_of_means_m)} m",
            f"  {'Trim':<18}: {means.trim_text}",
            rule,
            f"  {'Displacement':<18}: {fmt_number(hc.displacement_t)} t",
            f"  {'Ballast':<18}: {fmt_number(hc.ballast_t)} t",
            f"  {'Bunkers':<18}: {fmt_number(hc.bunkers_t)} t",
            f"  {'Fresh water':<18}: {fmt_number(hc.fresh_water_t)} t",
            f"  {'Constant':<18}: {fmt_number(hc.constant_t)} t",
            f"  {'Net':<18}: {fmt_number(compute_net_t(hc))} t",
            rule,
        ]
    )
    if session.tank_tables:
        listing = ", ".join(f"{t.name} ({t.mode})" for t in session.tank_tables)
    else:
        listing = "none"
    lines.append(f"  {'Tank tables':<18}: {listing}")
    lines.append(rule)
    return "\n".join(line.ljust(STATEMENT_WIDTH) for line in lines)


# --------------------------------------------------------------------------
# Session persistence (F5)
# --------------------------------------------------------------------------
SESSION_KEYS = ("schema_version", "header", "hull_condition", "tank_tables")
HEADER_KEYS = ("vessel", "voyage", "port", "date", "surveyor")
HULL_KEYS = (
    "kind",
    "forward_port",
    "forward_starboard",
    "midship_port",
    "midship_starboard",
    "aft_port",
    "aft_starboard",
    "displacement_t",
    "ballast_t",
    "bunkers_t",
    "fresh_water_t",
    "constant_t",
)
TANK_KEYS = ("name", "mode", "trim_headers_m", "measurements_m", "volumes_m3")


def hull_condition_to_dict(hc: HullCondition) -> dict[str, Any]:
    return {
        "kind": hc.kind,
        "forward_port": hc.forward_port,
        "forward_starboard": hc.forward_starboard,
        "midship_port": hc.midship_port,
        "midship_starboard": hc.midship_starboard,
        "aft_port": hc.aft_port,
        "aft_starboard": hc.aft_starboard,
        "displacement_t": hc.displacement_t,
        "ballast_t": hc.ballast_t,
        "bunkers_t": hc.bunkers_t,
        "fresh_water_t": hc.fresh_water_t,
        "constant_t": hc.constant_t,
        "computed_net_t": hc.recompute_net(),
    }


def tank_table_to_dict(table: TankTable) -> dict[str, Any]:
    return {
        "name": table.name,
        "mode": table.mode,
        "trim_headers_m": list(table.trim_headers_m),
        "measurements_m": list(table.measurements_m),
        "volumes_m3": [list(row) for row in table.volumes_m3],
    }


def session_to_dict(session: Session) -> dict[str, Any]:
    return {
        "schema_version": SCHEMA_VERSION,
        "header": {
            "vessel": session.header.vessel,
            "voyage": session.header.voyage,
            "port": session.header.port,
            "date": session.header.date,
            "surveyor": session.header.surveyor,
        },
        "hull_condition": (
            hull_condition_to_dict(session.hull_condition)
            if session.hull_condition is not None
            else None
        ),
        "tank_tables": [tank_table_to_dict(t) for t in session.tank_tables],
    }


def _require_dict(value: Any, what: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise SurveyError(f"{what} must be a JSON object (got {describe(value)})")
    return value


def _require_text(value: Any, what: str) -> str:
    if not isinstance(value, str):
        raise SurveyError(f"field '{what}' must be text (got {describe(value)})")
    return value


def _header_from_dict(payload: Any) -> SurveyHeader:
    data = _require_dict(payload, "field 'header'")
    for key in data:
        if key not in HEADER_KEYS:
            raise SurveyError(f"unexpected header field '{key}'")
    for key in HEADER_KEYS:
        if key not in data:
            raise SurveyError(f"session file is missing header field '{key}'")
        _require_text(data[key], f"header.{key}")
    return SurveyHeader(
        vessel=data["vessel"],
        voyage=data["voyage"],
        port=data["port"],
        date=data["date"],
        surveyor=data["surveyor"],
    )


def _hull_from_dict(payload: Any) -> HullCondition:
    data = _require_dict(payload, "field 'hull_condition'")
    for key in data:
        if key not in HULL_KEYS and key != "computed_net_t":
            raise SurveyError(f"unexpected hull_condition field '{key}'")
    for key in HULL_KEYS:
        if key not in data:
            raise SurveyError(f"session file is missing required field 'hull_condition.{key}'")
    kind = _require_text(data["kind"], "hull_condition.kind")
    if kind not in HULL_KINDS:
        raise SurveyError(
            f"field 'hull_condition.kind' must be 'loaded' or 'empty' (got {describe(kind)})"
        )
    values: dict[str, float] = {}
    for name, minimum, maximum, unit in HULL_NUMERIC_FIELDS:
        values[name] = coerce_number(
            data[name],
            f"hull_condition.{name}",
            minimum=minimum,
            maximum=maximum,
            unit=unit,
        )
    return HullCondition(kind=kind, **values)


def _tank_from_dict(payload: Any, index: int) -> TankTable:
    data = _require_dict(payload, f"tank_tables[{index}]")
    for key in data:
        if key not in TANK_KEYS:
            raise SurveyError(f"unexpected tank_tables[{index}] field '{key}'")
    for key in TANK_KEYS:
        if key not in data:
            raise SurveyError(f"session file is missing tank_tables[{index}] field '{key}'")
    name = _require_text(data["name"], f"tank_tables[{index}].name").strip()
    mode = _require_text(data["mode"], f"tank_tables[{index}].mode")
    trims = data["trim_headers_m"]
    if not isinstance(trims, list):
        raise SurveyError(
            f"field 'tank_tables[{index}].trim_headers_m' must be a list of numbers"
        )
    measurements = data["measurements_m"]
    if not isinstance(measurements, list):
        raise SurveyError(
            f"field 'tank_tables[{index}].measurements_m' must be a list of numbers"
        )
    volumes = data["volumes_m3"]
    if not isinstance(volumes, list) or not all(isinstance(row, list) for row in volumes):
        raise SurveyError(
            f"field 'tank_tables[{index}].volumes_m3' must be a list of volume rows"
        )
    table = TankTable(
        name=name,
        mode=mode,
        trim_headers_m=list(trims),
        measurements_m=list(measurements),
        volumes_m3=[list(row) for row in volumes],
    )
    return validate_tank_table(table)


def session_from_dict(payload: Any) -> Session:
    """Build a complete Session from parsed JSON, validating everything."""
    data = _require_dict(payload, "session file")
    for key in data:
        if key not in SESSION_KEYS:
            raise SurveyError(f"unexpected top-level session field '{key}'")
    for key in SESSION_KEYS:
        if key not in data:
            raise SurveyError(f"session file is missing required field '{key}'")
    version = data["schema_version"]
    if isinstance(version, bool) or not isinstance(version, int):
        raise SurveyError(
            f"field 'schema_version' must be an integer (got {describe(version)})"
        )
    if version != SCHEMA_VERSION:
        raise SurveyError(
            f"unsupported schema_version {version} (this build reads version {SCHEMA_VERSION})"
        )
    header = _header_from_dict(data["header"])
    hull_payload = data["hull_condition"]
    hull = None if hull_payload is None else _hull_from_dict(hull_payload)
    tables_payload = data["tank_tables"]
    if not isinstance(tables_payload, list):
        raise SurveyError(
            f"field 'tank_tables' must be a list (got {describe(tables_payload)})"
        )
    tables = [_tank_from_dict(item, index) for index, item in enumerate(tables_payload)]
    session = Session(
        schema_version=version,
        header=header,
        hull_condition=hull,
        tank_tables=tables,
    )
    validate_session(session)
    return session


def save_session(session: Session, path_text: str) -> Path:
    """Write the session as JSON with full-precision numbers, atomically."""
    if not path_text.strip():
        raise SurveyError("session file path cannot be empty")
    path = Path(path_text.strip()).expanduser()
    payload = session_to_dict(session)
    try:
        text = json.dumps(payload, indent=2, ensure_ascii=False) + "\n"
    except (TypeError, ValueError) as exc:
        raise SurveyError(f"cannot serialise session: {exc}") from None
    directory = path.parent if str(path.parent) else Path(".")
    try:
        directory.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise SurveyError(
            f"cannot create directory '{directory}': {exc.strerror or exc}"
        ) from None
    temp_name = None
    try:
        with tempfile.NamedTemporaryFile(
            "w",
            encoding="utf-8",
            dir=str(directory),
            prefix=".fathomfleet-",
            suffix=".tmp",
            delete=False,
        ) as handle:
            temp_name = handle.name
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(temp_name, 0o644)
        os.replace(temp_name, path)
    except OSError as exc:
        if temp_name and os.path.exists(temp_name):
            try:
                os.unlink(temp_name)
            except OSError:
                pass
        raise SurveyError(
            f"cannot write session file '{path}': {exc.strerror or exc}"
        ) from None
    return path


def open_session(path_text: str) -> Session:
    """Read and fully validate a session file into fresh objects."""
    if not path_text.strip():
        raise SurveyError("session file path cannot be empty")
    path = Path(path_text.strip()).expanduser()
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        raise SurveyError(f"cannot read session file '{path}': no such file") from None
    except IsADirectoryError:
        raise SurveyError(f"cannot read session file '{path}': it is a directory") from None
    except OSError as exc:
        raise SurveyError(
            f"cannot read session file '{path}': {exc.strerror or exc}"
        ) from None
    except UnicodeDecodeError:
        raise SurveyError(f"cannot read session file '{path}': not UTF-8 text") from None
    try:
        payload = json.loads(text)
    except json.JSONDecodeError as exc:
        raise SurveyError(
            f"session file '{path}' is not valid JSON (line {exc.lineno}: {exc.msg})"
        ) from None
    return session_from_dict(payload)


# --------------------------------------------------------------------------
# Interactive application
# --------------------------------------------------------------------------
MENU_ITEMS: tuple[tuple[str, str], ...] = (
    ("1", "Survey header (vessel, voyage, port, date, surveyor)"),
    ("2", "Draft survey worksheet (loaded / empty hull)"),
    ("3", "Import tank table (CSV path or paste)"),
    ("4", "Trim correction lookup"),
    ("5", "List tank tables"),
    ("6", "Load-line statement"),
    ("7", "Save session"),
    ("8", "Open session"),
    ("0", "Exit"),
)


class App:
    """Menu-driven shell around one in-memory survey session."""

    def __init__(
        self,
        session: Optional[Session] = None,
        *,
        color: Optional[Colorizer] = None,
        echo_input: bool = False,
        unicode_ok: Optional[bool] = None,
        out: Any = None,
        err: Any = None,
    ) -> None:
        self.session = session if session is not None else Session()
        self.out = out if out is not None else sys.stdout
        self.err = err if err is not None else sys.stderr
        self.color = color if color is not None else Colorizer(False)
        self.echo_input = echo_input
        self.unicode_ok = (
            unicode_ok if unicode_ok is not None else stream_supports_unicode(self.out)
        )

    # -- low level io ----------------------------------------------------
    def write(self, text: str = "") -> None:
        self.out.write(text + "\n")
        self.out.flush()

    def error(self, message: str) -> None:
        self.out.flush()
        self.err.write(self.color.danger(f"Error: {message}") + "\n")
        self.err.flush()

    def rule(self, width: int = STATEMENT_WIDTH) -> str:
        return self.color.rule(rule_line(width, self.unicode_ok))

    def prompt(self, text: str) -> str:
        self.out.write(text)
        self.out.flush()
        line = sys.stdin.readline()
        if line == "":
            raise EOFError
        value = line.rstrip("\r\n")
        if self.echo_input:
            self.out.write(value + "\n")
            self.out.flush()
        return value

    # -- validated field prompts ----------------------------------------
    def ask_text(self, label: str, *, required: bool) -> str:
        while True:
            raw = self.prompt(f"  {label}{'' if required else ' (optional)'}: ")
            value = raw.strip()
            if value or not required:
                return value
            self.error(f"{label.lower()} cannot be empty")

    def ask_number(
        self,
        label: str,
        *,
        minimum: Optional[float] = None,
        maximum: Optional[float] = None,
        default: Optional[float] = None,
        unit: str = "",
    ) -> float:
        hint = f" [{default:g}]" if default is not None else ""
        while True:
            raw = self.prompt(f"  {label}{hint}: ")
            try:
                return parse_number(
                    raw,
                    label.lower(),
                    minimum=minimum,
                    maximum=maximum,
                    default=default,
                    unit=unit,
                )
            except SurveyError as exc:
                self.error(str(exc))

    def ask_number_text(
        self,
        label: str,
        *,
        minimum: Optional[float] = None,
        maximum: Optional[float] = None,
        unit: str = "",
    ) -> tuple[float, str]:
        """Return (value, raw text) so errors can echo exactly what was typed."""
        while True:
            raw = self.prompt(f"  {label}: ")
            try:
                value = parse_number(
                    raw, label.lower(), minimum=minimum, maximum=maximum, unit=unit
                )
            except SurveyError as exc:
                self.error(str(exc))
                continue
            return value, raw.strip()

    def ask_choice(self, label: str, options: Sequence[str]) -> str:
        joined = "/".join(options)
        while True:
            raw = self.prompt(f"  {label} [{joined}]: ")
            value = raw.strip().lower()
            if value in options:
                return value
            self.error(f"{label.lower()} must be one of {joined} (got '{raw.strip()}')")

    # -- screens ---------------------------------------------------------
    def show_banner(self) -> None:
        self.write(self.rule())
        self.write(self.color.accent(f"  {PROGRAM.upper()}  v{__version__}"))
        self.write("  Draft survey worksheet · trim correction lookup · load-line statement")
        self.write("  Metric units only: drafts, measurements and trim in metres; weights in tonnes.")
        self.write(self.rule())

    def show_menu(self) -> None:
        self.write("")
        self.write(f"  Session: {self.color.muted(self.session.summary())}")
        self.write(self.rule())
        for key, label in MENU_ITEMS:
            marker = self.color.accent(key) if key == "0" else key
            self.write(f"  {marker}) {label}")
        self.write(self.rule())

    def show_worksheet(self, hc: HullCondition) -> None:
        means = hull_means(hc)
        self.write("")
        self.write(self.color.accent(f"Draft survey worksheet — {hc.kind} hull"))
        self.write(self.rule())
        rows = [
            ("Forward mean (FP/FS)", f"{fmt_number(means.forward_m)} m"),
            ("Midship mean (MP/MS)", f"{fmt_number(means.midship_m)} m"),
            ("Aft mean (AP/AS)", f"{fmt_number(means.aft_m)} m"),
            ("Mean of means", f"{fmt_number(means.mean_of_means_m)} m"),
            ("Trim", means.trim_text),
        ]
        for label, value in rows:
            self.write(f"  {label:<22}: {value}")
        self.write(self.rule())
        weights = [
            ("Displacement", hc.displacement_t),
            ("Ballast", hc.ballast_t),
            ("Bunkers", hc.bunkers_t),
            ("Fresh water", hc.fresh_water_t),
            ("Constant", hc.constant_t),
            ("Net", compute_net_t(hc)),
        ]
        for label, value in weights:
            self.write(f"  {label:<22}: {fmt_number(value)} t")
        self.write(self.rule())

    def show_tables(self) -> None:
        if not self.session.tank_tables:
            self.write("  No tank tables imported yet. Use option 3 to import one.")
            return
        self.write("")
        self.write(self.color.accent("Tank tables on file"))
        self.write(self.rule())
        self.write(f"  {'Tank':<16} {'Mode':<8} {'Trim range (m)':<20} {'Measurements (m)':<18} Rows")
        for table in self.session.tank_tables:
            low, high = table.trim_span
            mlow, mhigh = table.measurement_span
            trim_range = f"{low:g} to {high:g}"
            measure_range = f"{mlow:g} to {mhigh:g}"
            self.write(
                f"  {table.name:<16} {table.mode:<8} {trim_range:<20} "
                f"{measure_range:<18} {len(table.measurements_m)}"
            )
        self.write(self.rule())

    # -- flows -----------------------------------------------------------
    def flow_header(self) -> None:
        self.write("")
        self.write(self.color.accent("Survey header"))
        self.write("  Vessel, port, date and surveyor are required; voyage is optional.")
        header = SurveyHeader(
            vessel=self.ask_text("Vessel", required=True),
            voyage=self.ask_text("Voyage", required=False),
            port=self.ask_text("Port", required=True),
            date=self.ask_text("Date", required=True),
            surveyor=self.ask_text("Surveyor", required=True),
        )
        self.session.header = header
        self.write(
            f"  Header saved for {header.vessel} "
            f"(voyage {header.voyage or '-'}, {header.port}, {header.date}, {header.surveyor})."
        )

    def flow_worksheet(self) -> None:
        self.write("")
        self.write(self.color.accent("Draft survey worksheet"))
        self.write("  Drafts are 0-30 m; weights are tonnes and must be 0 or more.")
        kind = self.ask_choice("Hull condition", HULL_KINDS)
        drafts: dict[str, float] = {}
        for field_name, label in (
            ("forward_port", "Forward port draft (m)"),
            ("forward_starboard", "Forward starboard draft (m)"),
            ("midship_port", "Midship port draft (m)"),
            ("midship_starboard", "Midship starboard draft (m)"),
            ("aft_port", "Aft port draft (m)"),
            ("aft_starboard", "Aft starboard draft (m)"),
        ):
            drafts[field_name] = self.ask_number(
                label, minimum=DRAFT_MIN_M, maximum=DRAFT_MAX_M, unit="m"
            )
        displacement = self.ask_number(
            "Displacement (t)", minimum=WEIGHT_MIN_T, unit="t"
        )
        ballast = self.ask_number(
            "Ballast (t)", minimum=WEIGHT_MIN_T, default=0.0, unit="t"
        )
        bunkers = self.ask_number(
            "Bunkers (t)", minimum=WEIGHT_MIN_T, default=0.0, unit="t"
        )
        fresh_water = self.ask_number(
            "Fresh water (t)", minimum=WEIGHT_MIN_T, default=0.0, unit="t"
        )
        constant = self.ask_number(
            "Constant (t)", minimum=WEIGHT_MIN_T, default=0.0, unit="t"
        )
        hc = HullCondition(
            kind=kind,
            displacement_t=displacement,
            ballast_t=ballast,
            bunkers_t=bunkers,
            fresh_water_t=fresh_water,
            constant_t=constant,
            **drafts,
        )
        validate_hull_condition(hc)
        self.session.hull_condition = hc
        self.show_worksheet(hc)

    def flow_import(self) -> None:
        self.write("")
        self.write(self.color.accent("Import tank table"))
        self.write("  Line 1: tank,<name>,mode,<sound|ullage>")
        self.write("  Line 2: measurement_m,<trim1>,<trim2>,...")
        self.write("  Then:   <measurement>,<vol1>,<vol2>,...")
        source = self.ask_choice("Source (1 = CSV path, 2 = paste)", ("1", "2"))
        if source == "1":
            path_text = self.prompt("  Enter CSV path: ")
            if not path_text.strip():
                self.error("CSV path cannot be empty")
                return
            self.write("  Reading tank table...")
            table = read_tank_table_file(path_text)
        else:
            self.write("  Paste table (blank line to end):")
            collected: list[str] = []
            while True:
                try:
                    line = self.prompt("")
                except EOFError:
                    break
                if line.strip() == "":
                    break
                collected.append(line)
            if not collected:
                self.error("no tank table rows were pasted")
                return
            self.write("  Reading tank table...")
            table = parse_tank_table("\n".join(collected))
        self.session.add_table(table)
        low, high = table.trim_span
        self.write(
            f"  Added tank table {self.color.accent(table.name)} (mode: {table.mode}) — "
            f"{len(table.measurements_m)} measurement rows × {len(table.trim_headers_m)} "
            f"trim columns ({low:g} to {high:g} m); available for lookup."
        )

    def flow_lookup(self) -> None:
        self.write("")
        self.write(self.color.accent("Trim correction lookup"))
        if not self.session.tank_tables:
            self.write("  No tank tables imported yet. Use option 3 to import one first.")
            return
        self.show_tables()
        while True:
            name = self.prompt("  Tank table name: ").strip()
            table = self.session.find_table(name)
            if table is not None:
                break
            self.error(f"unknown tank table '{name}'")
        measurement, measurement_text = self.ask_number_text(
            "Measurement (m)", minimum=MEASUREMENT_MIN_M, unit="m"
        )
        trim, trim_text = self.ask_number_text(
            "Trim (m)", minimum=TRIM_MIN_M, maximum=TRIM_MAX_M, unit="m"
        )
        self.write("  Interpolating...")
        result = interpolate_volume(
            table,
            measurement,
            trim,
            measurement_display=measurement_text,
            trim_display=trim_text,
        )
        self.write("")
        self.write(self.color.accent("Corrected tank volume"))
        self.write(self.rule())
        for line in result.lines():
            self.write(line)
        self.write(self.rule())

    def flow_statement(self) -> None:
        self.write("")
        self.write(self.color.accent("Load-line statement"))
        block = render_statement(self.session, unicode_ok=self.unicode_ok)
        self.write(block)
        self.write("  Copy the block above into the survey file.")

    def flow_save(self) -> None:
        self.write("")
        self.write(self.color.accent("Save session"))
        path_text = self.prompt("  Save session to path: ")
        if not path_text.strip():
            self.error("session file path cannot be empty")
            return
        path = save_session(self.session, path_text)
        self.write(f"  Session saved to {path} ({len(self.session.tank_tables)} tank table(s)).")

    def flow_open(self) -> None:
        self.write("")
        self.write(self.color.accent("Open session"))
        path_text = self.prompt("  Open session from path: ")
        if not path_text.strip():
            self.error("session file path cannot be empty")
            return
        self.write("  Reading session...")
        restored = open_session(path_text)
        self.session = restored
        self.write(
            f"  Session restored from {path_text.strip()}: "
            f"{restored.header.vessel or 'no vessel set'}, "
            f"{restored.hull_condition.kind if restored.hull_condition else 'no worksheet yet'}, "
            f"{len(restored.tank_tables)} tank table(s)."
        )

    # -- dispatch --------------------------------------------------------
    def dispatch(self, choice: str) -> bool:
        """Run one menu choice; return False when the session should end."""
        if choice == "0":
            return False
        handlers: dict[str, Callable[[], None]] = {
            "1": self.flow_header,
            "2": self.flow_worksheet,
            "3": self.flow_import,
            "4": self.flow_lookup,
            "5": self.show_tables,
            "6": self.flow_statement,
            "7": self.flow_save,
            "8": self.flow_open,
        }
        handler = handlers.get(choice)
        if handler is None:
            self.error(f"'{choice}' is not a menu choice — enter 0-8")
            return True
        try:
            handler()
        except SurveyError as exc:
            self.error(str(exc))
        return True

    def run(self, *, banner: bool = True) -> int:
        if banner:
            self.show_banner()
        while True:
            self.show_menu()
            try:
                choice = self.prompt("  Choice: ").strip()
            except EOFError:
                self.write("")
                self.write("End of input reached. Exiting FathomFleet.")
                return 0
            try:
                keep_running = self.dispatch(choice)
            except EOFError:
                self.write("")
                self.write("End of input reached. Exiting FathomFleet.")
                return 0
            if not keep_running:
                self.write("Exiting FathomFleet.")
                return 0


# --------------------------------------------------------------------------
# Entry point
# --------------------------------------------------------------------------
def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="fathomfleet.py",
        description=(
            "FathomFleet — draft survey worksheet for loaded and empty hulls, "
            "typed tank measurement tables, bilinear trim correction lookups and "
            "a copyable load-line statement. Metric units only."
        ),
        epilog=(
            "Interactive menu:\n"
            "  python3 fathomfleet.py                 start the menu (options 0-8)\n"
            "\n"
            "Scripted sessions (commands are piped to the same menu):\n"
            "  printf '0\\n' | python3 fathomfleet.py --echo-input\n"
            "  python3 fathomfleet.py --script session-commands.txt --echo-input\n"
            "\n"
            "Tank table text format (one parser for CSV files and paste):\n"
            "  tank,<name>,mode,<sound|ullage>\n"
            "  measurement_m,<trim1>,<trim2>,...\n"
            "  <measurement>,<vol1>,<vol2>,...\n"
            "\n"
            "Documented bounds: drafts 0-30 m; displacement and deductibles 0 t or\n"
            "more; measurements 0 m or more; trim and trim headers -30 to 30 m;\n"
            "volumes 0 m3 or more. Blank ballast, bunkers, fresh water and constant\n"
            "default to 0 t.\n"
            "\n"
            "Examples:\n"
            "  python3 fathomfleet.py --version\n"
            "  python3 fathomfleet.py --script examples/walkthrough.txt --echo-input\n"
            "  python3 fathomfleet.py --script examples/walkthrough-reopen.txt --echo-input\n"
            "  bash demo.sh                          recorded end-to-end walkthrough\n"
            "  python3 -m unittest tests/test_fathomfleet.py\n"
            "\n"
            "Ctrl-C or end of input at the menu prints an exit message and returns 0."
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
        add_help=True,
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"{PROGRAM} {__version__}",
        help="print the FathomFleet version and exit",
    )
    parser.add_argument(
        "--script",
        metavar="PATH",
        help="read menu choices from PATH instead of standard input",
    )
    parser.add_argument(
        "--echo-input",
        action="store_true",
        help="echo each scripted input line, so transcripts read like a typed session",
    )
    parser.add_argument(
        "--no-color",
        action="store_true",
        help="disable ANSI colour (also honoured: the NO_COLOR environment variable)",
    )
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    color = Colorizer(color_should_enable(sys.stdout, args.no_color))

    script_handle = None
    try:
        if args.script:
            try:
                script_handle = open(args.script, "r", encoding="utf-8")
            except OSError as exc:
                sys.stderr.write(
                    f"Error: cannot read script file '{args.script}': "
                    f"{exc.strerror or exc}\n"
                )
                return 1
            stdin_backup = sys.stdin
            sys.stdin = script_handle
        else:
            stdin_backup = None

        app = App(color=color, echo_input=args.echo_input)
        try:
            return app.run()
        except KeyboardInterrupt:
            app.write("")
            app.write("Interrupted. Exiting FathomFleet.")
            return 0
    finally:
        if stdin_backup is not None:
            sys.stdin = stdin_backup
        if script_handle is not None:
            script_handle.close()


if __name__ == "__main__":
    sys.exit(main())
