"""Unit and CLI tests for FathomFleet.

Run with:  python3 -m unittest tests/test_fathomfleet.py
"""

from __future__ import annotations

import json
import math
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import fathomfleet as ff  # noqa: E402

SCRIPT = str(ROOT / "fathomfleet.py")

PASTED_FO1 = """tank,FO1,mode,sound
measurement_m,-0.5,0,0.5
2,100,101,102
4,200,202,204
"""


def run_cli(stdin_text: str = "", *args: str) -> subprocess.CompletedProcess:
    """Run the CLI non-interactively, merging stderr into stdout in order."""
    return subprocess.run(
        [sys.executable, SCRIPT, "--no-color", *args],
        input=stdin_text,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        cwd=str(ROOT),
        timeout=60,
    )


def output_of(proc: subprocess.CompletedProcess) -> str:
    """stdout and stderr share one stream, so ordering is preserved."""
    return proc.stdout


def worksheet_stdin(kind: str, drafts: tuple[str, ...], weights: tuple[str, ...]) -> str:
    lines = ["2", kind, *drafts, *weights, "0"]
    return "\n".join(lines) + "\n"


class HullMeansTests(unittest.TestCase):
    def test_loaded_hull_means_and_trim_by_stern(self) -> None:
        hc = ff.HullCondition(
            kind="loaded",
            forward_port=8.0,
            forward_starboard=8.0,
            midship_port=9.0,
            midship_starboard=9.0,
            aft_port=10.0,
            aft_starboard=10.0,
            displacement_t=24500.0,
        )
        means = ff.hull_means(hc)
        self.assertAlmostEqual(means.forward_m, 8.0)
        self.assertAlmostEqual(means.midship_m, 9.0)
        self.assertAlmostEqual(means.aft_m, 10.0)
        self.assertAlmostEqual(means.mean_of_means_m, 9.0)
        self.assertAlmostEqual(means.trim_m, 2.0)
        self.assertEqual(means.trim_label, "by stern")
        self.assertEqual(means.trim_text, "+2.000 m by stern")

    def test_empty_hull_means_and_trim_by_bow(self) -> None:
        hc = ff.HullCondition(
            kind="empty",
            forward_port=10.0,
            forward_starboard=10.0,
            midship_port=10.0,
            midship_starboard=10.0,
            aft_port=8.0,
            aft_starboard=8.0,
            displacement_t=8100.0,
        )
        means = ff.hull_means(hc)
        self.assertAlmostEqual(means.trim_m, -2.0)
        self.assertEqual(means.trim_label, "by bow")
        self.assertEqual(means.trim_text, "-2.000 m by bow")
        for value in (
            hc.ballast_t,
            hc.bunkers_t,
            hc.fresh_water_t,
            hc.constant_t,
        ):
            self.assertEqual(value, 0.0)

    def test_even_keel_label(self) -> None:
        hc = ff.HullCondition(
            kind="loaded",
            forward_port=9.0,
            forward_starboard=9.0,
            midship_port=9.0,
            midship_starboard=9.0,
            aft_port=9.0,
            aft_starboard=9.0,
            displacement_t=1000.0,
        )
        means = ff.hull_means(hc)
        self.assertAlmostEqual(means.trim_m, 0.0)
        self.assertEqual(means.trim_label, "even keel")

    def test_net_is_displacement_minus_deductibles(self) -> None:
        hc = ff.HullCondition(
            kind="loaded",
            forward_port=8.1,
            forward_starboard=8.06,
            midship_port=9.02,
            midship_starboard=9.0,
            aft_port=10.14,
            aft_starboard=10.1,
            displacement_t=24500.0,
            ballast_t=3200.0,
            bunkers_t=410.0,
            fresh_water_t=95.0,
            constant_t=120.0,
        )
        self.assertAlmostEqual(ff.compute_net_t(hc), 20675.0)
        self.assertAlmostEqual(hc.computed_net_t, 20675.0)

    def test_net_is_recomputed_and_never_trusted(self) -> None:
        hc = ff.HullCondition(
            kind="loaded",
            forward_port=8.0,
            forward_starboard=8.0,
            midship_port=8.0,
            midship_starboard=8.0,
            aft_port=8.0,
            aft_starboard=8.0,
            displacement_t=1000.0,
            ballast_t=100.0,
            computed_net_t=999999.0,
        )
        self.assertAlmostEqual(hc.computed_net_t, 900.0)


class ValidationTests(unittest.TestCase):
    def test_missing_displacement_is_rejected_by_name(self) -> None:
        hc = ff.HullCondition(
            kind="loaded",
            forward_port=8.0,
            forward_starboard=8.0,
            midship_port=9.0,
            midship_starboard=9.0,
            aft_port=10.0,
            aft_starboard=10.0,
            displacement_t=None,  # type: ignore[arg-type]
        )
        with self.assertRaises(ff.SurveyError) as ctx:
            ff.validate_hull_condition(hc)
        self.assertIn("displacement_t", str(ctx.exception))

    def test_draft_above_thirty_metres_is_rejected(self) -> None:
        hc = ff.HullCondition(kind="loaded", forward_port=31.0, displacement_t=1.0)
        with self.assertRaises(ff.SurveyError) as ctx:
            ff.validate_hull_condition(hc)
        self.assertIn("forward_port", str(ctx.exception))
        self.assertIn("30", str(ctx.exception))

    def test_negative_draft_and_deductible_rejected(self) -> None:
        with self.assertRaises(ff.SurveyError):
            ff.validate_hull_condition(
                ff.HullCondition(kind="loaded", aft_port=-0.5, displacement_t=1.0)
            )
        with self.assertRaises(ff.SurveyError) as ctx:
            ff.validate_hull_condition(
                ff.HullCondition(kind="loaded", displacement_t=1.0, bunkers_t=-3.0)
            )
        self.assertIn("bunkers_t", str(ctx.exception))

    def test_unknown_hull_kind_rejected(self) -> None:
        with self.assertRaises(ff.SurveyError) as ctx:
            ff.validate_hull_condition(
                ff.HullCondition(kind="ballast", displacement_t=1.0)
            )
        self.assertIn("loaded", str(ctx.exception))

    def test_parse_number_bounds_and_messages(self) -> None:
        self.assertEqual(
            ff.parse_number("", "ballast", minimum=0.0, default=0.0), 0.0
        )
        with self.assertRaises(ff.SurveyError) as ctx:
            ff.parse_number("", "displacement", minimum=0.0)
        self.assertIn("displacement", str(ctx.exception))
        with self.assertRaises(ff.SurveyError) as ctx:
            ff.parse_number("abc", "forward port draft", minimum=0.0, maximum=30.0, unit="m")
        self.assertIn("forward port draft", str(ctx.exception))
        with self.assertRaises(ff.SurveyError):
            ff.parse_number("nan", "trim")
        with self.assertRaises(ff.SurveyError):
            ff.parse_number("inf", "trim")

    def test_header_requires_vessel_port_date_surveyor(self) -> None:
        header = ff.SurveyHeader(vessel="MV Kestrel Trader", port="Rotterdam", voyage="")
        self.assertEqual(header.missing_required_fields(), ["date", "surveyor"])
        with self.assertRaises(ff.SurveyError) as ctx:
            ff.validate_header(header)
        self.assertIn("date", str(ctx.exception))
        ff.validate_header(
            ff.SurveyHeader(
                vessel="MV Kestrel Trader",
                voyage="",
                port="Rotterdam",
                date="2025-03-11",
                surveyor="A. Okonkwo",
            )
        )


class TankTableImportTests(unittest.TestCase):
    def test_pasted_block_parses_into_a_table(self) -> None:
        table = ff.parse_tank_table(PASTED_FO1)
        self.assertEqual(table.name, "FO1")
        self.assertEqual(table.mode, "sound")
        self.assertEqual(table.trim_headers_m, [-0.5, 0.0, 0.5])
        self.assertEqual(table.measurements_m, [2.0, 4.0])
        self.assertEqual(table.volumes_m3, [[100.0, 101.0, 102.0], [200.0, 202.0, 204.0]])

    def test_csv_file_uses_the_same_parser(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "fo1.csv"
            path.write_text(PASTED_FO1, encoding="utf-8")
            from_file = ff.read_tank_table_file(str(path))
        from_text = ff.parse_tank_table(PASTED_FO1)
        self.assertEqual(from_file, from_text)

    def test_shipped_sample_csvs_import(self) -> None:
        for name in ("tank_ballast.csv", "tank_cargo.csv"):
            table = ff.read_tank_table_file(str(ROOT / "samples" / name))
            self.assertGreaterEqual(len(table.measurements_m), 2)
            self.assertGreaterEqual(len(table.trim_headers_m), 2)
            self.assertIn(table.mode, ff.TANK_MODES)

    def test_sample_tables_use_the_right_modes(self) -> None:
        cargo = ff.read_tank_table_file(str(ROOT / "samples" / "tank_cargo.csv"))
        ballast = ff.read_tank_table_file(str(ROOT / "samples" / "tank_ballast.csv"))
        self.assertEqual(cargo.mode, "sound")
        self.assertEqual(ballast.mode, "ullage")
        # sound: volume rises with the sounding; ullage: volume falls with the ullage
        self.assertTrue(
            all(
                cargo.volumes_m3[r][c] < cargo.volumes_m3[r + 1][c]
                for r in range(len(cargo.measurements_m) - 1)
                for c in range(len(cargo.trim_headers_m))
            )
        )
        self.assertTrue(
            all(
                ballast.volumes_m3[r][c] > ballast.volumes_m3[r + 1][c]
                for r in range(len(ballast.measurements_m) - 1)
                for c in range(len(ballast.trim_headers_m))
            )
        )

    def test_shipped_example_csvs_import(self) -> None:
        for name in ("tank_fo1_sound.csv", "tank_do_ullage.csv"):
            table = ff.read_tank_table_file(str(ROOT / "examples" / name))
            self.assertGreaterEqual(len(table.measurements_m), 2)
            self.assertIn(table.mode, ff.TANK_MODES)

    def test_trim_headers_must_be_strictly_increasing(self) -> None:
        text = "tank,FO1,mode,sound\nmeasurement_m,0,0.5,-0.5\n2,1,2,3\n4,4,5,6\n"
        with self.assertRaises(ff.SurveyError) as ctx:
            ff.parse_tank_table(text)
        message = str(ctx.exception)
        self.assertIn("trim header", message)
        self.assertIn("-0.5", message)

    def test_at_least_two_trim_columns_required(self) -> None:
        text = "tank,FO1,mode,sound\nmeasurement_m,0\n2,1\n4,2\n"
        with self.assertRaises(ff.SurveyError) as ctx:
            ff.parse_tank_table(text)
        self.assertIn("two trim headers", str(ctx.exception))

    def test_trim_header_must_be_numeric_and_in_bounds(self) -> None:
        bad_text = "tank,FO1,mode,sound\nmeasurement_m,0,abc\n2,1,2\n4,3,4\n"
        with self.assertRaises(ff.SurveyError) as ctx:
            ff.parse_tank_table(bad_text)
        self.assertIn("trim header", str(ctx.exception))
        wide_text = "tank,FO1,mode,sound\nmeasurement_m,0,31\n2,1,2\n4,3,4\n"
        with self.assertRaises(ff.SurveyError) as ctx:
            ff.parse_tank_table(wide_text)
        self.assertIn("31", str(ctx.exception))

    def test_at_least_two_measurement_rows_required(self) -> None:
        text = "tank,FO1,mode,sound\nmeasurement_m,0,0.5\n2,1,2\n"
        with self.assertRaises(ff.SurveyError) as ctx:
            ff.parse_tank_table(text)
        self.assertIn("two measurement rows", str(ctx.exception))

    def test_measurements_must_be_strictly_increasing(self) -> None:
        text = "tank,FO1,mode,sound\nmeasurement_m,0,0.5\n4,1,2\n2,3,4\n"
        with self.assertRaises(ff.SurveyError) as ctx:
            ff.parse_tank_table(text)
        self.assertIn("measurement row 2", str(ctx.exception))

    def test_row_with_missing_volume_names_the_row(self) -> None:
        text = "tank,FO1,mode,sound\nmeasurement_m,0,0.5\n2,1,2\n4,3\n"
        with self.assertRaises(ff.SurveyError) as ctx:
            ff.parse_tank_table(text)
        message = str(ctx.exception)
        self.assertIn("line 4", message)
        self.assertIn("expected 3", message)

    def test_non_numeric_volume_names_the_row(self) -> None:
        text = "tank,FO1,mode,sound\nmeasurement_m,0,0.5\n2,1,2\n4,3,abc\n"
        with self.assertRaises(ff.SurveyError) as ctx:
            ff.parse_tank_table(text)
        message = str(ctx.exception)
        self.assertIn("line 4", message)
        self.assertIn("volume column 2", message)

    def test_negative_volume_rejected(self) -> None:
        text = "tank,FO1,mode,sound\nmeasurement_m,0,0.5\n2,1,-2\n4,3,4\n"
        with self.assertRaises(ff.SurveyError) as ctx:
            ff.parse_tank_table(text)
        self.assertIn("volume column 2", str(ctx.exception))

    def test_header_shape_errors(self) -> None:
        cases = {
            "tanklet,FO1,mode,sound\nmeasurement_m,0,0.5\n2,1,2\n4,3,4\n": "'tank'",
            "tank,,mode,sound\nmeasurement_m,0,0.5\n2,1,2\n4,3,4\n": "tank name is empty",
            "tank,FO1,kind,sound\nmeasurement_m,0,0.5\n2,1,2\n4,3,4\n": "'mode'",
            "tank,FO1,mode,sounding\nmeasurement_m,0,0.5\n2,1,2\n4,3,4\n": "sound",
            "tank,FO1,mode,sound\nsounding_m,0,0.5\n2,1,2\n4,3,4\n": "measurement_m",
            "tank,FO1,mode,sound\nmeasurement_m,0,0.5\n": "two measurement rows",
            "": "empty",
        }
        for text, expected in cases.items():
            with self.subTest(text=text):
                with self.assertRaises(ff.SurveyError) as ctx:
                    ff.parse_tank_table(text)
                self.assertIn(expected, str(ctx.exception))

    def test_missing_csv_file_is_reported_in_one_line(self) -> None:
        with self.assertRaises(ff.SurveyError) as ctx:
            ff.read_tank_table_file("/nonexistent/path/to/table.csv")
        self.assertIn("cannot read CSV file", str(ctx.exception))


class SessionTableTests(unittest.TestCase):
    def setUp(self) -> None:
        self.session = ff.Session()
        self.session.add_table(ff.parse_tank_table(PASTED_FO1))

    def test_duplicate_tank_name_is_rejected_case_insensitively(self) -> None:
        duplicate = ff.parse_tank_table(PASTED_FO1.replace("tank,FO1", "tank,fo1"))
        with self.assertRaises(ff.SurveyError) as ctx:
            self.session.add_table(duplicate)
        self.assertIn("fo1", str(ctx.exception))
        self.assertIn("case-insensitive", str(ctx.exception))
        self.assertEqual(len(self.session.tank_tables), 1)
        self.assertEqual(self.session.tank_tables[0].name, "FO1")

    def test_find_table_is_case_insensitive(self) -> None:
        self.assertIsNotNone(self.session.find_table("fo1"))
        self.assertIsNotNone(self.session.find_table("  Fo1 "))
        self.assertIsNone(self.session.find_table("FO2"))


class LookupTests(unittest.TestCase):
    def setUp(self) -> None:
        self.table = ff.parse_tank_table(
            "tank,FO1,mode,sound\n"
            "measurement_m,-0.5,0,0.5\n"
            "2,100,110,120\n"
            "4,200,220,240\n"
        )

    def test_exact_corner_returns_table_volume(self) -> None:
        result = ff.interpolate_volume(self.table, 2.0, -0.5)
        self.assertAlmostEqual(result.volume_m3, 100.0)
        self.assertEqual(result.table_name, "FO1")
        self.assertEqual(result.mode, "sound")

    def test_trim_midpoint_interpolates_across_columns(self) -> None:
        result = ff.interpolate_volume(self.table, 2.0, 0.25)
        self.assertAlmostEqual(result.volume_m3, 115.0)

    def test_measurement_midpoint_interpolates_across_rows(self) -> None:
        result = ff.interpolate_volume(self.table, 3.0, 0.0)
        self.assertAlmostEqual(result.volume_m3, 165.0)

    def test_bilinear_interpolation_matches_hand_calculation(self) -> None:
        # row bracket 2->4 (fraction 0.5), column bracket 0->0.5 (fraction 0.5)
        result = ff.interpolate_volume(self.table, 3.0, 0.25)
        self.assertAlmostEqual(result.volume_m3, 172.5)

    def test_table_bounds_are_inclusive(self) -> None:
        self.assertAlmostEqual(ff.interpolate_volume(self.table, 4.0, 0.5).volume_m3, 240.0)
        self.assertAlmostEqual(ff.interpolate_volume(self.table, 2.0, 0.5).volume_m3, 120.0)

    def test_out_of_range_trim_names_the_value(self) -> None:
        with self.assertRaises(ff.SurveyError) as ctx:
            ff.interpolate_volume(self.table, 3.0, 1.0, trim_display="1.0")
        message = str(ctx.exception)
        self.assertIn("trim 1.0 is out of range", message)
        self.assertIn("FO1", message)

    def test_out_of_range_measurement_is_rejected(self) -> None:
        with self.assertRaises(ff.SurveyError) as ctx:
            ff.interpolate_volume(self.table, 9.0, 0.0, measurement_display="9.0")
        self.assertIn("measurement 9.0 is out of range", str(ctx.exception))

    def test_bundled_cargo_sample_lookup_returns_10_80_m3(self) -> None:
        table = ff.read_tank_table_file(str(ROOT / "samples" / "tank_cargo.csv"))
        result = ff.interpolate_volume(table, 2.25, -0.25)
        self.assertAlmostEqual(result.volume_m3, 10.80)
        self.assertEqual(result.table_name, "Cargo Hold 2")
        self.assertEqual(result.mode, "sound")

    def test_bundled_ballast_ullage_sample_lookup(self) -> None:
        table = ff.read_tank_table_file(str(ROOT / "samples" / "tank_ballast.csv"))
        self.assertEqual(table.mode, "ullage")
        result = ff.interpolate_volume(table, 1.5, 0.25)
        self.assertAlmostEqual(result.volume_m3, 149.55)
        self.assertEqual(result.mode, "ullage")

    def test_example_table_lookup_is_stable(self) -> None:
        table = ff.read_tank_table_file(str(ROOT / "examples" / "tank_fo1_sound.csv"))
        result = ff.interpolate_volume(table, 3.5, 0.25)
        self.assertAlmostEqual(result.volume_m3, 205.325)


class StatementTests(unittest.TestCase):
    def populated_session(self) -> ff.Session:
        session = ff.Session(
            header=ff.SurveyHeader(
                vessel="MV Kestrel Trader",
                voyage="14E",
                port="Rotterdam",
                date="2025-03-11",
                surveyor="A. Okonkwo",
            ),
            hull_condition=ff.HullCondition(
                kind="loaded",
                forward_port=8.0,
                forward_starboard=8.0,
                midship_port=9.0,
                midship_starboard=9.0,
                aft_port=10.0,
                aft_starboard=10.0,
                displacement_t=24500.0,
                ballast_t=3200.0,
                bunkers_t=410.0,
                fresh_water_t=95.0,
                constant_t=120.0,
            ),
        )
        session.add_table(ff.parse_tank_table(PASTED_FO1))
        return session

    def test_statement_contains_every_required_field(self) -> None:
        block = ff.render_statement(self.populated_session())
        for expected in (
            "MV Kestrel Trader",
            "14E",
            "Rotterdam",
            "2025-03-11",
            "A. Okonkwo",
            "Forward mean",
            "8.000 m",
            "Midship mean",
            "9.000 m",
            "Aft mean",
            "10.000 m",
            "Mean of means",
            "+2.000 m by stern",
            "24,500.000 t",
            "3,200.000 t",
            "410.000 t",
            "95.000 t",
            "120.000 t",
            "20,675.000 t",
        ):
            self.assertIn(expected, block)

    def test_statement_is_a_fixed_width_block(self) -> None:
        lines = ff.render_statement(self.populated_session()).splitlines()
        widths = {len(line) for line in lines}
        self.assertEqual(len(widths), 1)
        self.assertEqual(widths.pop(), ff.STATEMENT_WIDTH)

    def test_ascii_fallback_keeps_width(self) -> None:
        block = ff.render_statement(self.populated_session(), unicode_ok=False)
        self.assertNotIn("─", block)
        self.assertTrue(all(len(line) == ff.STATEMENT_WIDTH for line in block.splitlines()))

    def test_statement_without_worksheet_is_refused(self) -> None:
        session = self.populated_session()
        session.hull_condition = None
        with self.assertRaises(ff.SurveyError) as ctx:
            ff.render_statement(session)
        self.assertIn("Complete the draft survey worksheet", str(ctx.exception))

    def test_statement_without_header_names_missing_fields(self) -> None:
        session = self.populated_session()
        session.header = ff.SurveyHeader(vessel="MV Kestrel Trader", voyage="14E")
        with self.assertRaises(ff.SurveyError) as ctx:
            ff.render_statement(session)
        message = str(ctx.exception)
        self.assertIn("port", message)
        self.assertIn("date", message)
        self.assertIn("surveyor", message)


class SessionPersistenceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / "nested" / "session.json"
        self.session = ff.Session(
            header=ff.SurveyHeader(
                vessel="MV Kestrel Trader",
                voyage="",
                port="Rotterdam",
                date="2025-03-11",
                surveyor="A. Okonkwo",
            ),
            hull_condition=ff.HullCondition(
                kind="empty",
                forward_port=10.123456789,
                forward_starboard=10.0,
                midship_port=10.0,
                midship_starboard=10.0,
                aft_port=8.0,
                aft_starboard=8.0,
                displacement_t=8100.5,
                ballast_t=0.0,
                bunkers_t=12.25,
                fresh_water_t=0.0,
                constant_t=3.5,
            ),
        )
        self.session.add_table(ff.parse_tank_table(PASTED_FO1))

    def test_saved_file_has_the_documented_shape_and_full_precision(self) -> None:
        ff.save_session(self.session, str(self.path))
        payload = json.loads(self.path.read_text(encoding="utf-8"))
        self.assertEqual(
            sorted(payload), ["header", "hull_condition", "schema_version", "tank_tables"]
        )
        self.assertEqual(payload["schema_version"], ff.SCHEMA_VERSION)
        self.assertEqual(payload["hull_condition"]["forward_port"], 10.123456789)
        self.assertEqual(payload["tank_tables"][0]["volumes_m3"][0], [100.0, 101.0, 102.0])
        self.assertEqual(payload["header"]["voyage"], "")

    def test_save_leaves_no_temporary_files_behind(self) -> None:
        ff.save_session(self.session, str(self.path))
        leftovers = [p.name for p in self.path.parent.iterdir() if p.name != self.path.name]
        self.assertEqual(leftovers, [])

    def test_open_round_trips_every_numeric_value(self) -> None:
        ff.save_session(self.session, str(self.path))
        restored = ff.open_session(str(self.path))
        self.assertEqual(restored.header, self.session.header)
        self.assertEqual(restored.hull_condition, self.session.hull_condition)
        self.assertEqual(restored.tank_tables, self.session.tank_tables)
        self.assertAlmostEqual(
            restored.hull_condition.computed_net_t, 8100.5 - 12.25 - 3.5
        )

    def test_tampered_net_in_file_is_recomputed(self) -> None:
        ff.save_session(self.session, str(self.path))
        payload = json.loads(self.path.read_text(encoding="utf-8"))
        payload["hull_condition"]["computed_net_t"] = 999999.0
        self.path.write_text(json.dumps(payload), encoding="utf-8")
        restored = ff.open_session(str(self.path))
        self.assertAlmostEqual(restored.hull_condition.computed_net_t, 8100.5 - 12.25 - 3.5)

    def test_empty_session_round_trips(self) -> None:
        ff.save_session(ff.Session(), str(self.path))
        restored = ff.open_session(str(self.path))
        self.assertIsNone(restored.hull_condition)
        self.assertEqual(restored.tank_tables, [])

    def test_open_missing_file_raises_one_line_error(self) -> None:
        with self.assertRaises(ff.SurveyError) as ctx:
            ff.open_session(str(self.path))
        self.assertIn("cannot read session file", str(ctx.exception))
        self.assertNotIn("\n", str(ctx.exception))

    def test_open_invalid_json_is_rejected(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text("{not json", encoding="utf-8")
        with self.assertRaises(ff.SurveyError) as ctx:
            ff.open_session(str(self.path))
        self.assertIn("not valid JSON", str(ctx.exception))

    def test_open_missing_field_names_the_field(self) -> None:
        ff.save_session(self.session, str(self.path))
        payload = json.loads(self.path.read_text(encoding="utf-8"))
        del payload["hull_condition"]["displacement_t"]
        self.path.write_text(json.dumps(payload), encoding="utf-8")
        with self.assertRaises(ff.SurveyError) as ctx:
            ff.open_session(str(self.path))
        self.assertIn("hull_condition.displacement_t", str(ctx.exception))

    def test_open_missing_top_level_section_is_rejected(self) -> None:
        ff.save_session(self.session, str(self.path))
        payload = json.loads(self.path.read_text(encoding="utf-8"))
        del payload["tank_tables"]
        self.path.write_text(json.dumps(payload), encoding="utf-8")
        with self.assertRaises(ff.SurveyError) as ctx:
            ff.open_session(str(self.path))
        self.assertIn("tank_tables", str(ctx.exception))

    def test_open_unknown_schema_version_is_rejected(self) -> None:
        ff.save_session(self.session, str(self.path))
        payload = json.loads(self.path.read_text(encoding="utf-8"))
        payload["schema_version"] = 7
        self.path.write_text(json.dumps(payload), encoding="utf-8")
        with self.assertRaises(ff.SurveyError) as ctx:
            ff.open_session(str(self.path))
        self.assertIn("schema_version 7", str(ctx.exception))

    def test_open_non_numeric_field_is_rejected(self) -> None:
        ff.save_session(self.session, str(self.path))
        payload = json.loads(self.path.read_text(encoding="utf-8"))
        payload["hull_condition"]["aft_port"] = "ten"
        self.path.write_text(json.dumps(payload), encoding="utf-8")
        with self.assertRaises(ff.SurveyError) as ctx:
            ff.open_session(str(self.path))
        self.assertIn("hull_condition.aft_port", str(ctx.exception))

    def test_open_out_of_bounds_value_is_rejected(self) -> None:
        ff.save_session(self.session, str(self.path))
        payload = json.loads(self.path.read_text(encoding="utf-8"))
        payload["hull_condition"]["aft_port"] = 44.0
        self.path.write_text(json.dumps(payload), encoding="utf-8")
        with self.assertRaises(ff.SurveyError) as ctx:
            ff.open_session(str(self.path))
        self.assertIn("hull_condition.aft_port", str(ctx.exception))

    def test_open_unsorted_tank_table_is_rejected(self) -> None:
        ff.save_session(self.session, str(self.path))
        payload = json.loads(self.path.read_text(encoding="utf-8"))
        payload["tank_tables"][0]["trim_headers_m"] = [0.5, -0.5]
        self.path.write_text(json.dumps(payload), encoding="utf-8")
        with self.assertRaises(ff.SurveyError) as ctx:
            ff.open_session(str(self.path))
        self.assertIn("trim header", str(ctx.exception))

    def test_open_duplicate_tank_names_are_rejected(self) -> None:
        ff.save_session(self.session, str(self.path))
        payload = json.loads(self.path.read_text(encoding="utf-8"))
        second = json.loads(json.dumps(payload["tank_tables"][0]))
        second["name"] = "fo1"
        payload["tank_tables"].append(second)
        self.path.write_text(json.dumps(payload), encoding="utf-8")
        with self.assertRaises(ff.SurveyError) as ctx:
            ff.open_session(str(self.path))
        self.assertIn("duplicate tank name", str(ctx.exception))

    def test_open_non_list_tank_tables_is_rejected(self) -> None:
        ff.save_session(self.session, str(self.path))
        payload = json.loads(self.path.read_text(encoding="utf-8"))
        payload["tank_tables"] = {"FO1": {}}
        self.path.write_text(json.dumps(payload), encoding="utf-8")
        with self.assertRaises(ff.SurveyError) as ctx:
            ff.open_session(str(self.path))
        self.assertIn("tank_tables", str(ctx.exception))

    def test_failed_open_leaves_the_session_object_untouched(self) -> None:
        ff.save_session(self.session, str(self.path))
        corrupt = self.path.parent / "corrupt.json"
        corrupt.write_text('{"schema_version": 1}', encoding="utf-8")
        before = ff.session_to_dict(self.session)
        with self.assertRaises(ff.SurveyError):
            ff.open_session(str(corrupt))
        self.assertEqual(ff.session_to_dict(self.session), before)


class MenuFlowTests(unittest.TestCase):
    def test_exit_choice_returns_status_zero(self) -> None:
        proc = run_cli("0\n")
        self.assertEqual(proc.returncode, 0)
        self.assertIn("Exiting FathomFleet.", output_of(proc))

    def test_eof_at_menu_exits_cleanly_without_traceback(self) -> None:
        proc = run_cli("")
        self.assertEqual(proc.returncode, 0)
        text = output_of(proc)
        self.assertIn("End of input reached. Exiting FathomFleet.", text)
        self.assertNotIn("Traceback", text)

    def test_ctrl_c_at_menu_exits_cleanly(self) -> None:
        proc = subprocess.Popen(
            [sys.executable, SCRIPT, "--no-color"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            cwd=str(ROOT),
        )
        assert proc.stdout is not None
        buffered = b""
        while b"Choice:" not in buffered:
            chunk = proc.stdout.read(1)
            if not chunk:
                break
            buffered += chunk
        self.assertIn(b"Choice:", buffered)
        proc.send_signal(signal.SIGINT)
        rest = proc.communicate(timeout=30)[0]
        text = (buffered + rest).decode("utf-8")
        self.assertEqual(proc.returncode, 0)
        self.assertIn("Interrupted. Exiting FathomFleet.", text)
        self.assertNotIn("Traceback", text)

    def test_invalid_menu_choices_reprompt_without_exiting(self) -> None:
        proc = run_cli("9\nzz\n0\n")
        text = output_of(proc)
        self.assertEqual(proc.returncode, 0)
        self.assertIn("'9' is not a menu choice", text)
        self.assertIn("'zz' is not a menu choice", text)
        self.assertEqual(text.count("Choice:"), 3)

    def test_help_and_version(self) -> None:
        help_proc = run_cli("", "--help")
        self.assertEqual(help_proc.returncode, 0)
        self.assertIn("usage:", help_proc.stdout)
        self.assertIn("measurement_m", help_proc.stdout)
        self.assertIn("Examples:", help_proc.stdout)
        version_proc = run_cli("", "--version")
        self.assertEqual(version_proc.returncode, 0)
        self.assertIn(ff.__version__, version_proc.stdout)

    def test_worksheet_flow_displays_means_and_signed_trim(self) -> None:
        proc = run_cli(
            worksheet_stdin(
                "loaded",
                ("8", "8", "9", "9", "10", "10"),
                ("24500", "3200", "410", "95", "120"),
            )
        )
        text = output_of(proc)
        self.assertEqual(proc.returncode, 0)
        self.assertIn("Forward mean (FP/FS)  : 8.000 m", text)
        self.assertIn("Midship mean (MP/MS)  : 9.000 m", text)
        self.assertIn("Aft mean (AP/AS)      : 10.000 m", text)
        self.assertIn("Mean of means         : 9.000 m", text)
        self.assertIn("+2.000 m by stern", text)
        self.assertIn("Net                   : 20,675.000 t", text)

    def test_blank_deductibles_default_to_zero_tonnes(self) -> None:
        proc = run_cli(
            worksheet_stdin("empty", ("10", "10", "10", "10", "8", "8"), ("8100", "", "", "", ""))
        )
        text = output_of(proc)
        self.assertEqual(proc.returncode, 0)
        self.assertIn("-2.000 m by bow", text)
        self.assertIn("Ballast               : 0.000 t", text)
        self.assertIn("Bunkers               : 0.000 t", text)
        self.assertIn("Fresh water           : 0.000 t", text)
        self.assertIn("Constant              : 0.000 t", text)
        self.assertIn("Net                   : 8,100.000 t", text)

    def test_invalid_field_shows_one_line_error_and_reprompts(self) -> None:
        stdin = worksheet_stdin(
            "loaded",
            ("31", "8", "8", "9", "9", "10", "10"),
            ("24500", "", "", "", ""),
        )
        proc = run_cli(stdin)
        text = output_of(proc)
        self.assertEqual(proc.returncode, 0)
        self.assertIn(
            "Error: forward port draft (m) must be between 0 and 30 m (got '31')", text
        )
        self.assertIn("Forward mean (FP/FS)  : 8.000 m", text)

    def test_invalid_hull_condition_reprompts(self) -> None:
        stdin = "2\nballast\nempty\n10\n10\n10\n10\n8\n8\n8100\n\n\n\n\n0\n"
        proc = run_cli(stdin)
        text = output_of(proc)
        self.assertEqual(proc.returncode, 0)
        self.assertIn("Error: hull condition must be one of loaded/empty", text)
        self.assertIn("-2.000 m by bow", text)

    def test_eof_mid_worksheet_leaves_no_worksheet_behind(self) -> None:
        proc = run_cli("2\nloaded\n8\n")
        text = output_of(proc)
        self.assertEqual(proc.returncode, 0)
        self.assertNotIn("Traceback", text)
        self.assertNotIn("Mean of means", text)
        self.assertIn("End of input reached", text)

    def test_paste_import_then_lookup(self) -> None:
        stdin = "\n".join(
            [
                "3",
                "2",
                *PASTED_FO1.splitlines(),
                "",
                "4",
                "fo1",
                "3",
                "0.25",
                "0",
            ]
        ) + "\n"
        proc = run_cli(stdin)
        text = output_of(proc)
        self.assertEqual(proc.returncode, 0)
        self.assertIn("Added tank table FO1", text)
        self.assertIn("(mode: sound)", text)
        self.assertIn("Corrected volume    : 152.250 m3", text)

    def test_sample_cargo_lookup_through_the_menu(self) -> None:
        stdin = (
            "\n".join(
                ["3", "1", "samples/tank_cargo.csv", "4", "Cargo Hold 2", "2.25", "-0.25", "0"]
            )
            + "\n"
        )
        proc = run_cli(stdin)
        text = output_of(proc)
        self.assertEqual(proc.returncode, 0, text)
        self.assertIn("Added tank table Cargo Hold 2 (mode: sound)", text)
        self.assertIn("Corrected volume    : 10.800 m3", text)

    def test_sample_ballast_table_imports_through_the_menu(self) -> None:
        stdin = "3\n1\nsamples/tank_ballast.csv\n5\n0\n"
        proc = run_cli(stdin)
        text = output_of(proc)
        self.assertEqual(proc.returncode, 0, text)
        self.assertIn("Added tank table WB1 Port (mode: ullage)", text)
        self.assertIn("WB1 Port", text)

    def test_sample_ballast_ullage_lookup_through_the_menu(self) -> None:
        stdin = "\n".join(
            ["3", "1", "samples/tank_ballast.csv", "4", "WB1 Port", "1.5", "0.25", "0"]
        ) + "\n"
        proc = run_cli(stdin)
        text = output_of(proc)
        self.assertEqual(proc.returncode, 0, text)
        self.assertIn("Corrected volume    : 149.550 m3", text)
        self.assertIn("WB1 Port (mode: ullage)", text)

    def test_csv_import_flow(self) -> None:
        stdin = f"3\n1\nexamples/tank_fo1_sound.csv\n0\n"
        proc = run_cli(stdin)
        text = output_of(proc)
        self.assertEqual(proc.returncode, 0)
        self.assertIn("Added tank table FO1 (mode: sound)", text)

    def test_import_duplicate_in_menu_keeps_existing_table(self) -> None:
        stdin = "\n".join(
            [
                "3",
                "1",
                "examples/tank_fo1_sound.csv",
                "3",
                "2",
                *PASTED_FO1.replace("tank,FO1", "tank,fo1").splitlines(),
                "",
                "5",
                "0",
            ]
        ) + "\n"
        proc = run_cli(stdin)
        text = output_of(proc)
        self.assertIn("already exists as 'FO1'", text)
        self.assertEqual(text.count("Added tank table"), 1)

    def test_import_rejects_bad_trim_headers_with_one_line_error(self) -> None:
        stdin = "\n".join(
            ["3", "2", "tank,FO1,mode,sound", "measurement_m,0,0.5,-0.5", "2,1,2,3", "4,4,5,6", "", "0"]
        ) + "\n"
        proc = run_cli(stdin)
        text = output_of(proc)
        self.assertEqual(proc.returncode, 0)
        self.assertIn("Error: tank table 'FO1': trim header 3", text)
        self.assertNotIn("Added tank table", text)

    def test_lookup_with_no_tables_invites_an_import(self) -> None:
        proc = run_cli("4\n0\n")
        text = output_of(proc)
        self.assertIn("No tank tables imported yet", text)

    def test_lookup_rejects_unknown_table_name(self) -> None:
        stdin = "\n".join(["3", "1", "examples/tank_fo1_sound.csv", "4", "NOPE", "FO1", "3", "0", "0"]) + "\n"
        proc = run_cli(stdin)
        text = output_of(proc)
        self.assertIn("Error: unknown tank table 'NOPE'", text)
        self.assertIn("Corrected volume", text)

    def test_lookup_out_of_range_trim_prints_message_without_volume(self) -> None:
        stdin = "\n".join(["3", "1", "examples/tank_fo1_sound.csv", "4", "FO1", "3", "1.0", "0"]) + "\n"
        proc = run_cli(stdin)
        text = output_of(proc)
        self.assertEqual(proc.returncode, 0)
        self.assertIn("Error: trim 1.0 is out of range for tank table 'FO1'", text)
        self.assertNotIn("Corrected volume", text)

    def test_lookup_rejects_non_numeric_values(self) -> None:
        stdin = "\n".join(["3", "1", "examples/tank_fo1_sound.csv", "4", "FO1", "three", "3", "0", "0"]) + "\n"
        proc = run_cli(stdin)
        text = output_of(proc)
        self.assertIn("Error: measurement (m) must be a number", text)
        self.assertIn("Corrected volume", text)

    def test_statement_flow_without_worksheet_explains_what_is_missing(self) -> None:
        proc = run_cli("6\n0\n")
        text = output_of(proc)
        self.assertEqual(proc.returncode, 0)
        self.assertIn("Complete the draft survey worksheet", text)
        self.assertNotIn("LOAD-LINE STATEMENT", text)

    def test_statement_flow_without_header_names_missing_fields(self) -> None:
        stdin = "2\nloaded\n8\n8\n9\n9\n10\n10\n24500\n\n\n\n\n6\n0\n"
        proc = run_cli(stdin)
        text = output_of(proc)
        self.assertIn("Error: Complete the survey header", text)
        self.assertIn("vessel", text)

    def test_list_tables_shows_name_and_mode(self) -> None:
        stdin = f"3\n1\nexamples/tank_fo1_sound.csv\n3\n1\nexamples/tank_do_ullage.csv\n5\n0\n"
        proc = run_cli(stdin)
        text = output_of(proc)
        self.assertEqual(proc.returncode, 0)
        self.assertIn("FO1", text)
        self.assertIn("sound", text)
        self.assertIn("DO Service", text)
        self.assertIn("ullage", text)

    def test_script_file_drives_the_same_menu(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            script = Path(tmp) / "commands.txt"
            script.write_text("3\n1\nexamples/tank_fo1_sound.csv\n5\n0\n", encoding="utf-8")
            proc = run_cli("", "--script", str(script))
        text = output_of(proc)
        self.assertEqual(proc.returncode, 0)
        self.assertIn("Added tank table FO1", text)

    def test_missing_script_file_reports_error_and_nonzero_status(self) -> None:
        proc = run_cli("", "--script", "/nonexistent/commands.txt")
        self.assertEqual(proc.returncode, 1)
        self.assertIn("cannot read script file", output_of(proc))


class EndToEndSessionTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / "kestrel-session.json"

    def test_full_menu_walkthrough_saves_and_reopens(self) -> None:
        first = "\n".join(
            [
                "1",
                "MV Kestrel Trader",
                "14E",
                "Rotterdam",
                "2025-03-11",
                "A. Okonkwo",
                "2",
                "loaded",
                "8.10",
                "8.06",
                "9.02",
                "9.00",
                "10.14",
                "10.10",
                "24500",
                "3200",
                "410",
                "95",
                "120",
                "3",
                "1",
                "examples/tank_fo1_sound.csv",
                "3",
                "2",
                *PASTED_FO1.splitlines(),
                "",
                "4",
                "FO1",
                "3.5",
                "0.25",
                "6",
                "7",
                str(self.path),
                "0",
            ]
        ) + "\n"
        proc = run_cli(first)
        text = output_of(proc)
        self.assertEqual(proc.returncode, 0, text)
        self.assertIn("+2.040 m by stern", text)
        self.assertIn("Mean of means         : 9.070 m", text)
        self.assertIn("Corrected volume    : 205.325 m3", text)
        self.assertIn("LOAD-LINE STATEMENT", text)
        self.assertIn("Net               : 20,675.000 t", text)
        self.assertIn("Session saved to", text)
        self.assertTrue(self.path.exists())

        second = f"8\n{self.path}\n6\n0\n"
        reopen = run_cli(second)
        reopen_text = output_of(reopen)
        self.assertEqual(reopen.returncode, 0, reopen_text)
        self.assertIn("Session restored from", reopen_text)
        self.assertIn("MV Kestrel Trader, loaded, 1 tank table(s).", reopen_text)
        self.assertIn("Forward mean      : 8.080 m", reopen_text)
        self.assertIn("Net               : 20,675.000 t", reopen_text)

    def test_corrupt_session_keeps_the_current_worksheet_and_tables(self) -> None:
        corrupt = Path(self.tmp.name) / "corrupt.json"
        corrupt.write_text('{"schema_version": 1, "header": {}}', encoding="utf-8")
        stdin = "\n".join(
            [
                "1",
                "MV Kestrel Trader",
                "14E",
                "Rotterdam",
                "2025-03-11",
                "A. Okonkwo",
                "2",
                "loaded",
                "8",
                "8",
                "9",
                "9",
                "10",
                "10",
                "24500",
                "",
                "",
                "",
                "",
                "3",
                "1",
                "examples/tank_fo1_sound.csv",
                "8",
                str(corrupt),
                "6",
                "5",
                "0",
            ]
        ) + "\n"
        proc = run_cli(stdin)
        text = output_of(proc)
        self.assertEqual(proc.returncode, 0, text)
        self.assertIn("Error: session file is missing required field 'hull_condition'", text)
        self.assertNotIn("Session restored from", text)
        self.assertIn("LOAD-LINE STATEMENT", text)
        self.assertIn("MV Kestrel Trader", text)
        self.assertIn("+2.000 m by stern", text)
        self.assertIn("FO1", text)

    def test_missing_session_file_keeps_current_data(self) -> None:
        stdin = "\n".join(
            [
                "1",
                "MV Kestrel Trader",
                "14E",
                "Rotterdam",
                "2025-03-11",
                "A. Okonkwo",
                "2",
                "loaded",
                "8",
                "8",
                "9",
                "9",
                "10",
                "10",
                "24500",
                "",
                "",
                "",
                "",
                "8",
                str(Path(self.tmp.name) / "absent.json"),
                "6",
                "0",
            ]
        ) + "\n"
        proc = run_cli(stdin)
        text = output_of(proc)
        self.assertIn("Error: cannot read session file", text)
        self.assertIn("LOAD-LINE STATEMENT", text)
        self.assertIn("MV Kestrel Trader", text)

    def test_saved_session_numbers_are_full_precision(self) -> None:
        stdin = "\n".join(
            [
                "1",
                "MV Kestrel Trader",
                "14E",
                "Rotterdam",
                "2025-03-11",
                "A. Okonkwo",
                "2",
                "loaded",
                "8.123456789",
                "8.0",
                "9.0",
                "9.0",
                "10.0",
                "10.0",
                "24500.75",
                "",
                "",
                "",
                "",
                "7",
                str(self.path),
                "0",
            ]
        ) + "\n"
        proc = run_cli(stdin)
        self.assertEqual(proc.returncode, 0, output_of(proc))
        payload = json.loads(self.path.read_text(encoding="utf-8"))
        self.assertEqual(payload["hull_condition"]["forward_port"], 8.123456789)
        self.assertEqual(payload["hull_condition"]["displacement_t"], 24500.75)
        self.assertAlmostEqual(
            payload["hull_condition"]["computed_net_t"], 24500.75
        )
        # The statement still displays rounded values.
        rerun = run_cli(f"8\n{self.path}\n6\n0\n")
        self.assertIn("Forward mean      : 8.062 m", output_of(rerun))


if __name__ == "__main__":
    unittest.main()
