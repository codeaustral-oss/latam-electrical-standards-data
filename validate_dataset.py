#!/usr/bin/env python3
"""Validate LATAM electrical standards JSON/CSV integrity and provenance fields.

Uses only the Python standard library so contributors and consumers can verify
schema structure, JSON-to-CSV parity, and required ``source`` / ``edition``
provenance metadata without installing extra dependencies.
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import sys
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any, TypeGuard

JSON_FILENAME = "latam-standards.json"
STANDARDS_CSV_FILENAME = "latam-standards.csv"
AMPACITY_CSV_FILENAME = "copper-ampacity-b1.csv"

REQUIRED_TOP_LEVEL_KEYS: tuple[str, ...] = (
    "schema_version",
    "updated",
    "standards",
    "copper_pvc_70c_method_b1",
)

STANDARD_REQUIRED_STRING_FIELDS: tuple[str, ...] = (
    "country",
    "code",
    "nominal_v_1ph",
    "nominal_v_3ph",
    "grounding_schemes",
)

STANDARD_REQUIRED_NUMBER_FIELDS: tuple[str, ...] = (
    "freq_hz",
    "max_vdrop_lighting_pct",
    "max_vdrop_other_pct",
    "rcd_ma",
)

PROVENANCE_FIELDS: tuple[str, ...] = ("source", "edition")

STANDARDS_CSV_SHARED_STRING_FIELDS: tuple[str, ...] = (
    "country",
    "code",
    "nominal_v_1ph",
    "nominal_v_3ph",
)

STANDARDS_CSV_REQUIRED_COLUMNS: tuple[str, ...] = (
    "country",
    "code",
    "nominal_v_1ph",
    "nominal_v_3ph",
    "freq_hz",
    "max_vdrop_lighting_pct",
    "max_vdrop_other_pct",
    "rcd_ma",
)

AMPACITY_REQUIRED_NUMBER_FIELDS: tuple[str, ...] = (
    "section_mm2",
    "ampacity_2cond_a",
    "ampacity_3cond_a",
    "typical_breaker_a",
)

AMPACITY_CSV_REQUIRED_COLUMNS: tuple[str, ...] = AMPACITY_REQUIRED_NUMBER_FIELDS


class DatasetInputError(ValueError):
    """Raised when required dataset files are missing or cannot be parsed."""


@dataclass
class ValidationReport:
    """Structured result from validating a dataset directory."""

    data_dir: str
    require_provenance: bool
    standards_count: int = 0
    ampacity_count: int = 0
    errors: list[str] = field(default_factory=list)
    provenance_issues: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.errors

    def to_dict(self) -> dict[str, Any]:
        return {
            "data_dir": self.data_dir,
            "ok": self.ok,
            "require_provenance": self.require_provenance,
            "standards_count": self.standards_count,
            "ampacity_count": self.ampacity_count,
            "provenance_issue_count": len(self.provenance_issues),
            "provenance_issues": self.provenance_issues,
            "error_count": len(self.errors),
            "errors": self.errors,
        }


def _reject_json_constant(constant: str) -> Any:
    raise ValueError(f"Non-standard JSON constant is not allowed: {constant}")


def _is_non_empty_string(value: Any) -> TypeGuard[str]:
    return isinstance(value, str) and bool(value.strip())


def _is_positive_finite_number(value: Any) -> TypeGuard[int | float]:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    return math.isfinite(value) and value > 0


def _parse_positive_csv_number(raw: str) -> float | None:
    text = raw.strip()
    if not text:
        return None
    try:
        num = float(text)
    except ValueError:
        return None
    if not math.isfinite(num) or num <= 0:
        return None
    return num


def _format_standard_label(index: int, record: Any) -> str:
    if isinstance(record, dict):
        country = record.get("country")
        code = record.get("code")
        country_str = country.strip() if isinstance(country, str) and country.strip() else "?"
        code_str = code.strip() if isinstance(code, str) and code.strip() else "?"
        return f"standards[{index}] ({country_str} / {code_str})"
    return f"standards[{index}]"


def _load_json(path: Path) -> Any:
    if not path.is_file():
        raise DatasetInputError(f"Missing required file: {path}")
    try:
        raw = path.read_text(encoding="utf-8")
        return json.loads(raw, parse_constant=_reject_json_constant)
    except (OSError, UnicodeDecodeError, ValueError) as exc:
        raise DatasetInputError(f"Failed to parse JSON file {path}: {exc}") from exc


def _load_csv(path: Path) -> tuple[list[str], list[dict[str, str]]]:
    if not path.is_file():
        raise DatasetInputError(f"Missing required file: {path}")
    try:
        with path.open("r", encoding="utf-8-sig", newline="") as handle:
            reader = csv.DictReader(handle)
            if reader.fieldnames is None:
                raise DatasetInputError(f"CSV file has no header row: {path}")
            headers = list(reader.fieldnames)
            if len(headers) != len(set(headers)):
                raise DatasetInputError(f"CSV file has duplicate header columns: {path}")
            rows: list[dict[str, str]] = []
            for line_no, row in enumerate(reader, start=2):
                if None in row:
                    raise DatasetInputError(
                        f"Malformed CSV row {line_no} in {path}: extra column(s)"
                    )
                if any(value is None for value in row.values()):
                    raise DatasetInputError(
                        f"Malformed CSV row {line_no} in {path}: missing column(s)"
                    )
                rows.append(row)
            return headers, rows
    except (OSError, UnicodeDecodeError, csv.Error) as exc:
        raise DatasetInputError(f"Failed to parse CSV file {path}: {exc}") from exc


def check_standards_provenance(
    standards: list[Any],
    csv_headers: list[str] | None = None,
    csv_rows: list[dict[str, str]] | None = None,
) -> list[str]:
    """Return provenance issues for missing or blank ``source`` / ``edition`` fields."""
    issues: list[str] = []

    for idx, record in enumerate(standards):
        label = _format_standard_label(idx, record)
        if not isinstance(record, dict):
            issues.append(f"{label}: expected JSON object for provenance check")
            continue
        for field_name in PROVENANCE_FIELDS:
            if field_name not in record:
                issues.append(f"{label}: missing required provenance field '{field_name}'")
            elif not _is_non_empty_string(record[field_name]):
                issues.append(
                    f"{label}: provenance field '{field_name}' must be a non-empty string"
                )

    if csv_headers is not None:
        for field_name in PROVENANCE_FIELDS:
            if field_name not in csv_headers:
                issues.append(
                    f"{STANDARDS_CSV_FILENAME}: missing required provenance column '{field_name}'"
                )
            elif csv_rows is not None:
                for row_idx, row in enumerate(csv_rows, start=2):
                    if not row.get(field_name, "").strip():
                        country = row.get("country", "").strip() or "?"
                        code = row.get("code", "").strip() or "?"
                        issues.append(
                            f"{STANDARDS_CSV_FILENAME} row {row_idx} ({country} / {code}): "
                            f"missing or blank provenance field '{field_name}'"
                        )

    return issues


def _validate_standards_json(
    standards: Any,
    errors: list[str],
) -> dict[tuple[str, str], dict[str, Any]]:
    indexed: dict[tuple[str, str], dict[str, Any]] = {}
    if not isinstance(standards, list) or not standards:
        errors.append(f"{JSON_FILENAME}: 'standards' must be a non-empty list")
        return indexed

    for idx, record in enumerate(standards):
        label = _format_standard_label(idx, record)
        if not isinstance(record, dict):
            errors.append(f"{label}: expected object")
            continue

        for field_name in STANDARD_REQUIRED_STRING_FIELDS:
            if field_name not in record:
                errors.append(f"{label}: missing required field '{field_name}'")
            elif not _is_non_empty_string(record[field_name]):
                errors.append(f"{label}: field '{field_name}' must be a non-empty string")

        for field_name in STANDARD_REQUIRED_NUMBER_FIELDS:
            if field_name not in record:
                errors.append(f"{label}: missing required field '{field_name}'")
            elif not _is_positive_finite_number(record[field_name]):
                errors.append(f"{label}: field '{field_name}' must be a positive finite number")

        country = record.get("country")
        code = record.get("code")
        if _is_non_empty_string(country) and _is_non_empty_string(code):
            key = (country, code)
            if key in indexed:
                errors.append(f"{label}: duplicate standard key ({country} / {code})")
            else:
                indexed[key] = record

    return indexed


def _validate_standards_csv_parity(
    json_standards: dict[tuple[str, str], dict[str, Any]],
    headers: list[str],
    rows: list[dict[str, str]],
    errors: list[str],
) -> None:
    missing_cols = [col for col in STANDARDS_CSV_REQUIRED_COLUMNS if col not in headers]
    for col in missing_cols:
        errors.append(f"{STANDARDS_CSV_FILENAME}: missing required column '{col}'")
    if missing_cols:
        return

    present_provenance_cols = [col for col in PROVENANCE_FIELDS if col in headers]
    csv_indexed: dict[tuple[str, str], dict[str, str]] = {}

    for row_idx, row in enumerate(rows, start=2):
        country = row["country"]
        code = row["code"]
        if not country.strip() or not code.strip():
            errors.append(
                f"{STANDARDS_CSV_FILENAME} row {row_idx}: 'country' and 'code' must be non-empty"
            )
            continue
        key = (country, code)
        if key in csv_indexed:
            errors.append(
                f"{STANDARDS_CSV_FILENAME} row {row_idx}: duplicate key ({country} / {code})"
            )
            continue
        csv_indexed[key] = row

    for key in sorted(set(json_standards) - set(csv_indexed)):
        errors.append(
            f"{STANDARDS_CSV_FILENAME}: missing row for JSON standard ({key[0]} / {key[1]})"
        )
    for key in sorted(set(csv_indexed) - set(json_standards)):
        errors.append(
            f"{STANDARDS_CSV_FILENAME}: unexpected row not in JSON ({key[0]} / {key[1]})"
        )

    for key in sorted(set(json_standards) & set(csv_indexed)):
        j_row = json_standards[key]
        c_row = csv_indexed[key]
        label = f"standard ({key[0]} / {key[1]})"

        for field_name in STANDARDS_CSV_SHARED_STRING_FIELDS:
            j_val = j_row.get(field_name)
            c_val = c_row.get(field_name, "")
            if isinstance(j_val, str) and j_val != c_val:
                errors.append(
                    f"{label}: '{field_name}' mismatch between JSON ({j_val!r}) and CSV ({c_val!r})"
                )

        for field_name in STANDARD_REQUIRED_NUMBER_FIELDS:
            j_val = j_row.get(field_name)
            c_raw = c_row.get(field_name, "")
            c_num = _parse_positive_csv_number(c_raw)
            if c_num is None:
                errors.append(
                    f"{STANDARDS_CSV_FILENAME} {label}: invalid positive number for "
                    f"'{field_name}': {c_raw!r}"
                )
            elif _is_positive_finite_number(j_val) and not math.isclose(
                float(j_val), c_num, rel_tol=0.0, abs_tol=1e-9
            ):
                errors.append(
                    f"{label}: '{field_name}' mismatch between JSON ({j_val!r}) and CSV ({c_raw!r})"
                )

        for field_name in present_provenance_cols:
            j_val = j_row.get(field_name)
            c_val = c_row.get(field_name, "")
            j_norm = j_val if isinstance(j_val, str) else ""
            if j_norm != c_val:
                errors.append(
                    f"{label}: provenance field '{field_name}' mismatch between "
                    f"JSON ({j_val!r}) and CSV ({c_val!r})"
                )


def _validate_ampacity_json(
    entries: Any,
    errors: list[str],
) -> dict[float, dict[str, Any]]:
    indexed: dict[float, dict[str, Any]] = {}
    if not isinstance(entries, list) or not entries:
        errors.append(f"{JSON_FILENAME}: 'copper_pvc_70c_method_b1' must be a non-empty list")
        return indexed

    for idx, record in enumerate(entries):
        label = f"copper_pvc_70c_method_b1[{idx}]"
        if not isinstance(record, dict):
            errors.append(f"{label}: expected object")
            continue

        for field_name in AMPACITY_REQUIRED_NUMBER_FIELDS:
            if field_name not in record:
                errors.append(f"{label}: missing required field '{field_name}'")
            elif not _is_positive_finite_number(record[field_name]):
                errors.append(f"{label}: field '{field_name}' must be a positive finite number")

        section = record.get("section_mm2")
        if _is_positive_finite_number(section):
            key = float(section)
            if key in indexed:
                errors.append(f"{label}: duplicate section_mm2 value {section!r}")
            else:
                indexed[key] = record

    return indexed


def _validate_ampacity_csv_parity(
    json_entries: dict[float, dict[str, Any]],
    headers: list[str],
    rows: list[dict[str, str]],
    errors: list[str],
) -> None:
    missing_cols = [col for col in AMPACITY_CSV_REQUIRED_COLUMNS if col not in headers]
    for col in missing_cols:
        errors.append(f"{AMPACITY_CSV_FILENAME}: missing required column '{col}'")
    if missing_cols:
        return

    csv_indexed: dict[float, dict[str, str]] = {}
    for row_idx, row in enumerate(rows, start=2):
        section_raw = row["section_mm2"]
        section_num = _parse_positive_csv_number(section_raw)
        if section_num is None:
            errors.append(
                f"{AMPACITY_CSV_FILENAME} row {row_idx}: invalid positive number for "
                f"'section_mm2': {section_raw!r}"
            )
            continue
        if section_num in csv_indexed:
            errors.append(
                f"{AMPACITY_CSV_FILENAME} row {row_idx}: duplicate section_mm2 value {section_raw!r}"
            )
            continue
        csv_indexed[section_num] = row

    for section in sorted(set(json_entries) - set(csv_indexed)):
        errors.append(
            f"{AMPACITY_CSV_FILENAME}: missing row for JSON section_mm2={section:g}"
        )
    for section in sorted(set(csv_indexed) - set(json_entries)):
        errors.append(
            f"{AMPACITY_CSV_FILENAME}: unexpected row not in JSON section_mm2={section:g}"
        )

    for section in sorted(set(json_entries) & set(csv_indexed)):
        j_row = json_entries[section]
        c_row = csv_indexed[section]
        label = f"ampacity (section_mm2={section:g})"
        for field_name in AMPACITY_REQUIRED_NUMBER_FIELDS:
            j_val = j_row.get(field_name)
            c_raw = c_row.get(field_name, "")
            c_num = _parse_positive_csv_number(c_raw)
            if c_num is None:
                errors.append(
                    f"{AMPACITY_CSV_FILENAME} {label}: invalid positive number for "
                    f"'{field_name}': {c_raw!r}"
                )
            elif _is_positive_finite_number(j_val) and not math.isclose(
                float(j_val), c_num, rel_tol=0.0, abs_tol=1e-9
            ):
                errors.append(
                    f"{label}: '{field_name}' mismatch between JSON ({j_val!r}) and CSV ({c_raw!r})"
                )


def validate_dataset(
    data_dir: Path,
    *,
    require_provenance: bool = False,
) -> ValidationReport:
    """Validate dataset files inside ``data_dir`` and return a structured report."""
    report = ValidationReport(data_dir=str(data_dir), require_provenance=require_provenance)

    data = _load_json(data_dir / JSON_FILENAME)
    std_headers, std_rows = _load_csv(data_dir / STANDARDS_CSV_FILENAME)
    amp_headers, amp_rows = _load_csv(data_dir / AMPACITY_CSV_FILENAME)

    if not isinstance(data, dict):
        report.errors.append(f"{JSON_FILENAME}: top-level value must be a JSON object")
        return report

    for key in REQUIRED_TOP_LEVEL_KEYS:
        if key not in data:
            report.errors.append(f"{JSON_FILENAME}: missing required top-level key '{key}'")

    if "schema_version" in data and not _is_non_empty_string(data["schema_version"]):
        report.errors.append(f"{JSON_FILENAME}: 'schema_version' must be a non-empty string")

    if "updated" in data:
        updated_val = data["updated"]
        if not _is_non_empty_string(updated_val):
            report.errors.append(f"{JSON_FILENAME}: 'updated' must be an ISO date string")
        else:
            try:
                date.fromisoformat(updated_val)
            except ValueError:
                report.errors.append(
                    f"{JSON_FILENAME}: 'updated' must be a valid YYYY-MM-DD date, got {updated_val!r}"
                )

    raw_standards = data.get("standards")
    if isinstance(raw_standards, list):
        report.standards_count = len(raw_standards)
    json_standards = _validate_standards_json(raw_standards, report.errors)
    _validate_standards_csv_parity(json_standards, std_headers, std_rows, report.errors)

    raw_ampacity = data.get("copper_pvc_70c_method_b1")
    if isinstance(raw_ampacity, list):
        report.ampacity_count = len(raw_ampacity)
    json_ampacity = _validate_ampacity_json(raw_ampacity, report.errors)
    _validate_ampacity_csv_parity(json_ampacity, amp_headers, amp_rows, report.errors)

    if isinstance(raw_standards, list):
        report.provenance_issues = check_standards_provenance(raw_standards, std_headers, std_rows)
        if require_provenance:
            report.errors.extend(report.provenance_issues)

    return report


def _render_text(report: ValidationReport) -> str:
    lines = [
        f"Validated dataset in {report.data_dir}",
        f"Standards: {report.standards_count} | Ampacity rows: {report.ampacity_count}",
    ]
    if report.errors:
        lines.append(f"Errors ({len(report.errors)}):")
        for issue in report.errors:
            lines.append(f"  - {issue}")
    else:
        lines.append("Schema & parity: OK")

    if not report.require_provenance and report.provenance_issues:
        lines.append(
            f"Provenance warnings ({len(report.provenance_issues)}, pass --require-provenance to fail):"
        )
        for issue in report.provenance_issues:
            lines.append(f"  - {issue}")
    elif report.require_provenance and not report.provenance_issues:
        lines.append("Provenance: OK")

    lines.append("Result: PASS" if report.ok else "Result: FAIL")
    return "\n".join(lines)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Validate LATAM electrical standards JSON/CSV parity and provenance metadata."
    )
    parser.add_argument(
        "--data-dir",
        type=Path,
        default=Path("."),
        help="Directory containing latam-standards.json, latam-standards.csv, and copper-ampacity-b1.csv.",
    )
    parser.add_argument(
        "--require-provenance",
        action="store_true",
        help="Fail validation if any standard record or CSV row is missing non-empty 'source' or 'edition'.",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Emit validation report as JSON.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        report = validate_dataset(args.data_dir, require_provenance=args.require_provenance)
    except DatasetInputError as exc:
        if args.json:
            print(json.dumps({"ok": False, "data_dir": str(args.data_dir), "errors": [str(exc)]}, indent=2))
        else:
            print(f"Input error: {exc}", file=sys.stderr)
        return 2

    if args.json:
        print(json.dumps(report.to_dict(), indent=2))
    else:
        print(_render_text(report))
    return 0 if report.ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
