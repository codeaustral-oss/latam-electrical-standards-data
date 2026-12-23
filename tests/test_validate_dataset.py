"""Regression tests for validate_dataset.py using synthetic fixtures."""

from __future__ import annotations

import copy
import csv
import io
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

import validate_dataset as vd


def _make_synthetic_dataset(*, include_provenance: bool = True) -> dict[str, Any]:
    """Return a minimal synthetic dataset unrelated to real regulatory values."""
    standard: dict[str, Any] = {
        "country": "Syntheticland",
        "code": "SYN-LV-01",
        "nominal_v_1ph": "200V",
        "nominal_v_3ph": "350V",
        "freq_hz": 50,
        "max_vdrop_lighting_pct": 3.0,
        "max_vdrop_other_pct": 5.0,
        "grounding_schemes": "TT, TN-S",
        "rcd_ma": 30,
    }
    if include_provenance:
        standard["source"] = "Synthetic Standards Body (fixture)"
        standard["edition"] = "2026-test"

    return {
        "schema_version": "1.0.0",
        "updated": "2026-12-23",
        "standards": [standard],
        "copper_pvc_70c_method_b1": [
            {
                "section_mm2": 1.5,
                "ampacity_2cond_a": 10.0,
                "ampacity_3cond_a": 9.0,
                "typical_breaker_a": 6,
            }
        ],
    }


def _write_fixture(
    directory: Path,
    dataset: dict[str, Any],
    *,
    include_csv_provenance_cols: bool = True,
    csv_std_overrides: list[dict[str, str]] | None = None,
    csv_amp_overrides: list[dict[str, str]] | None = None,
) -> None:
    (directory / vd.JSON_FILENAME).write_text(json.dumps(dataset, indent=2), encoding="utf-8")

    std_cols = list(vd.STANDARDS_CSV_REQUIRED_COLUMNS)
    if include_csv_provenance_cols:
        std_cols.extend(vd.PROVENANCE_FIELDS)

    with (directory / vd.STANDARDS_CSV_FILENAME).open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=std_cols)
        writer.writeheader()
        if csv_std_overrides is not None:
            for row in csv_std_overrides:
                writer.writerow(row)
        else:
            for item in dataset["standards"]:
                writer.writerow({col: str(item.get(col, "")) for col in std_cols})

    amp_cols = list(vd.AMPACITY_CSV_REQUIRED_COLUMNS)
    with (directory / vd.AMPACITY_CSV_FILENAME).open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=amp_cols)
        writer.writeheader()
        if csv_amp_overrides is not None:
            for row in csv_amp_overrides:
                writer.writerow(row)
        else:
            for item in dataset["copper_pvc_70c_method_b1"]:
                writer.writerow({col: str(item.get(col, "")) for col in amp_cols})


def _run_cli(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(REPO_ROOT / "validate_dataset.py"), *args],
        capture_output=True,
        text=True,
        check=False,
    )


class TestProvenanceSyntheticFixtures(unittest.TestCase):
    """Verify missing, blank, invalid, or mismatched source and edition fields are caught."""

    def test_complete_synthetic_fixture_passes_with_require_provenance(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            _write_fixture(tmp_path, _make_synthetic_dataset(include_provenance=True))
            report = vd.validate_dataset(tmp_path, require_provenance=True)
            self.assertTrue(report.ok, report.errors)
            self.assertEqual(report.provenance_issues, [])
            self.assertEqual(report.errors, [])
            self.assertEqual(report.standards_count, 1)
            self.assertEqual(report.ampacity_count, 1)

    def test_missing_source_and_edition_pass_default_but_fail_strict(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            _write_fixture(
                tmp_path,
                _make_synthetic_dataset(include_provenance=False),
                include_csv_provenance_cols=False,
            )

            default_report = vd.validate_dataset(tmp_path, require_provenance=False)
            self.assertTrue(default_report.ok, default_report.errors)
            self.assertEqual(len(default_report.provenance_issues), 4)

            strict_report = vd.validate_dataset(tmp_path, require_provenance=True)
            self.assertFalse(strict_report.ok)
            joined = "\n".join(strict_report.errors)
            self.assertIn("missing required provenance field 'source'", joined)
            self.assertIn("missing required provenance field 'edition'", joined)
            self.assertIn("missing required provenance column 'source'", joined)
            self.assertIn("missing required provenance column 'edition'", joined)

    def test_missing_only_source_is_reported(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            dataset = _make_synthetic_dataset(include_provenance=True)
            del dataset["standards"][0]["source"]
            _write_fixture(tmp_path, dataset)

            report = vd.validate_dataset(tmp_path, require_provenance=True)
            self.assertFalse(report.ok)
            joined = "\n".join(report.errors)
            self.assertIn("missing required provenance field 'source'", joined)
            self.assertIn("missing or blank provenance field 'source'", joined)
            self.assertNotIn("provenance field 'edition'", joined)

    def test_missing_only_edition_is_reported(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            dataset = _make_synthetic_dataset(include_provenance=True)
            del dataset["standards"][0]["edition"]
            _write_fixture(tmp_path, dataset)

            report = vd.validate_dataset(tmp_path, require_provenance=True)
            self.assertFalse(report.ok)
            joined = "\n".join(report.errors)
            self.assertIn("missing required provenance field 'edition'", joined)
            self.assertIn("missing or blank provenance field 'edition'", joined)
            self.assertNotIn("provenance field 'source'", joined)

    def test_blank_null_and_non_string_provenance_values_rejected(self) -> None:
        invalid_values: list[Any] = ["", "   \t  ", None, 2026, ["ref"], {"url": "x"}]
        for field_name in ("source", "edition"):
            for bad_value in invalid_values:
                with self.subTest(field=field_name, value=bad_value):
                    dataset = _make_synthetic_dataset(include_provenance=True)
                    dataset["standards"][0][field_name] = bad_value
                    issues = vd.check_standards_provenance(dataset["standards"])
                    self.assertEqual(len(issues), 1, issues)
                    self.assertIn(f"'{field_name}' must be a non-empty string", issues[0])

    def test_json_with_provenance_but_csv_missing_provenance_column_fails_strict(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            _write_fixture(
                tmp_path,
                _make_synthetic_dataset(include_provenance=True),
                include_csv_provenance_cols=False,
            )
            report = vd.validate_dataset(tmp_path, require_provenance=True)
            self.assertFalse(report.ok)
            self.assertIn(
                "latam-standards.csv: missing required provenance column 'source'",
                report.errors,
            )
            self.assertIn(
                "latam-standards.csv: missing required provenance column 'edition'",
                report.errors,
            )

    def test_json_and_csv_provenance_mismatch_fails_even_in_default_mode(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            dataset = _make_synthetic_dataset(include_provenance=True)
            csv_row = {
                col: str(dataset["standards"][0][col])
                for col in (*vd.STANDARDS_CSV_REQUIRED_COLUMNS, *vd.PROVENANCE_FIELDS)
            }
            csv_row["edition"] = "2024-stale"
            _write_fixture(tmp_path, dataset, csv_std_overrides=[csv_row])

            report = vd.validate_dataset(tmp_path, require_provenance=False)
            self.assertFalse(report.ok)
            self.assertTrue(
                any("provenance field 'edition' mismatch" in err for err in report.errors),
                report.errors,
            )


class TestSchemaParityAndCli(unittest.TestCase):
    """Verify schema checks, JSON/CSV parity checks, error handling, and CLI output."""

    def test_numeric_mismatch_between_json_and_csv_fails(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            dataset = _make_synthetic_dataset(include_provenance=True)
            csv_row = {
                col: str(dataset["standards"][0][col])
                for col in (*vd.STANDARDS_CSV_REQUIRED_COLUMNS, *vd.PROVENANCE_FIELDS)
            }
            csv_row["max_vdrop_lighting_pct"] = "4.0"
            _write_fixture(tmp_path, dataset, csv_std_overrides=[csv_row])

            report = vd.validate_dataset(tmp_path)
            self.assertFalse(report.ok)
            self.assertTrue(
                any("max_vdrop_lighting_pct" in err and "mismatch" in err for err in report.errors),
                report.errors,
            )

    def test_ampacity_missing_row_and_mismatch_fail(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            dataset = _make_synthetic_dataset(include_provenance=True)
            _write_fixture(tmp_path, dataset, csv_amp_overrides=[])

            report = vd.validate_dataset(tmp_path)
            self.assertFalse(report.ok)
            self.assertTrue(
                any("missing row for JSON section_mm2=1.5" in err for err in report.errors),
                report.errors,
            )

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            dataset = _make_synthetic_dataset(include_provenance=True)
            amp_row = {
                col: str(dataset["copper_pvc_70c_method_b1"][0][col])
                for col in vd.AMPACITY_CSV_REQUIRED_COLUMNS
            }
            amp_row["ampacity_2cond_a"] = "12.5"
            _write_fixture(tmp_path, dataset, csv_amp_overrides=[amp_row])

            report = vd.validate_dataset(tmp_path)
            self.assertFalse(report.ok)
            self.assertTrue(
                any("ampacity_2cond_a" in err and "mismatch" in err for err in report.errors),
                report.errors,
            )

    def test_boolean_and_non_positive_numbers_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            dataset = _make_synthetic_dataset(include_provenance=True)
            dataset["standards"][0]["rcd_ma"] = True
            dataset["copper_pvc_70c_method_b1"][0]["section_mm2"] = -1.5
            _write_fixture(tmp_path, dataset)

            report = vd.validate_dataset(tmp_path)
            self.assertFalse(report.ok)
            self.assertTrue(
                any("field 'rcd_ma' must be a positive finite number" in err for err in report.errors),
                report.errors,
            )
            self.assertTrue(
                any(
                    "field 'section_mm2' must be a positive finite number" in err
                    for err in report.errors
                ),
                report.errors,
            )

    def test_duplicate_keys_and_invalid_updated_date_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            dataset = _make_synthetic_dataset(include_provenance=True)
            dataset["updated"] = "not-a-date"
            dataset["standards"].append(copy.deepcopy(dataset["standards"][0]))
            dataset["copper_pvc_70c_method_b1"].append(
                copy.deepcopy(dataset["copper_pvc_70c_method_b1"][0])
            )
            _write_fixture(tmp_path, dataset)

            report = vd.validate_dataset(tmp_path)
            self.assertFalse(report.ok)
            self.assertTrue(any("'updated'" in err for err in report.errors), report.errors)
            self.assertTrue(any("duplicate standard key" in err for err in report.errors), report.errors)
            self.assertTrue(any("duplicate section_mm2" in err for err in report.errors), report.errors)

    def test_malformed_json_and_missing_file_return_exit_2(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            missing_res = _run_cli("--data-dir", str(tmp_path), "--json")
            self.assertEqual(missing_res.returncode, 2)
            payload = json.loads(missing_res.stdout)
            self.assertFalse(payload["ok"])

            (tmp_path / vd.JSON_FILENAME).write_text("{bad json", encoding="utf-8")
            bad_json_res = _run_cli("--data-dir", str(tmp_path))
            self.assertEqual(bad_json_res.returncode, 2)
            self.assertIn("Failed to parse JSON file", bad_json_res.stderr)

    def test_nan_json_constant_rejected_with_exit_2(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            dataset = _make_synthetic_dataset(include_provenance=True)
            _write_fixture(tmp_path, dataset)
            bad_text = (tmp_path / vd.JSON_FILENAME).read_text(encoding="utf-8").replace(
                "3.0", "NaN", 1
            )
            (tmp_path / vd.JSON_FILENAME).write_text(bad_text, encoding="utf-8")

            res = _run_cli("--data-dir", str(tmp_path))
            self.assertEqual(res.returncode, 2)
            self.assertIn("Non-standard JSON constant", res.stderr)

    def test_malformed_csv_column_count_rejected_with_exit_2(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            _write_fixture(tmp_path, _make_synthetic_dataset(include_provenance=True))
            csv_path = tmp_path / vd.STANDARDS_CSV_FILENAME
            buf = io.StringIO(csv_path.read_text(encoding="utf-8"))
            lines = buf.getvalue().splitlines()
            lines[-1] = lines[-1] + ",unexpected_extra"
            csv_path.write_text("\n".join(lines) + "\n", encoding="utf-8")

            res = _run_cli("--data-dir", str(tmp_path))
            self.assertEqual(res.returncode, 2)
            self.assertIn("extra column", res.stderr)

    def test_cli_json_output_on_complete_synthetic_fixture(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            _write_fixture(tmp_path, _make_synthetic_dataset(include_provenance=True))
            res = _run_cli("--data-dir", str(tmp_path), "--require-provenance", "--json")
            self.assertEqual(res.returncode, 0, res.stderr)
            payload = json.loads(res.stdout)
            self.assertTrue(payload["ok"])
            self.assertEqual(payload["error_count"], 0)
            self.assertEqual(payload["provenance_issue_count"], 0)


class TestRepositoryDatasetReadOnly(unittest.TestCase):
    """Read-only regression checks against the committed repository dataset."""

    def test_repo_dataset_structure_and_parity_pass(self) -> None:
        res = _run_cli("--data-dir", str(REPO_ROOT), "--json")
        self.assertEqual(res.returncode, 0, res.stderr)
        payload = json.loads(res.stdout)
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["standards_count"], 8)
        self.assertEqual(payload["ampacity_count"], 12)
        self.assertEqual(payload["error_count"], 0)

    def test_repo_dataset_flags_missing_source_and_edition_when_required(self) -> None:
        res = _run_cli("--data-dir", str(REPO_ROOT), "--require-provenance", "--json")
        self.assertEqual(res.returncode, 1, res.stderr)
        payload = json.loads(res.stdout)
        self.assertFalse(payload["ok"])
        self.assertEqual(payload["standards_count"], 8)
        # 8 JSON records * 2 fields + 2 missing CSV provenance columns.
        self.assertEqual(payload["provenance_issue_count"], 18)
        self.assertEqual(payload["error_count"], 18)


if __name__ == "__main__":
    unittest.main()
