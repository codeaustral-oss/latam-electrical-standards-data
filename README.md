# LATAM Low-Voltage Electrical Standards Open Dataset (MIT)

Machine-readable JSON and CSV reference tables comparing low-voltage electrical installation codes across Latin America (**ABNT NBR 5410, AEA 90364, NOM-001-SEDE, RETIE/NTC 2050, RIC/NCh Elec 4, CNE, UTE, REBT**) plus IEC 60364 / NBR 5410 Method B1 PVC 70 °C copper conductor ampacity tables (1.5 mm² – 120 mm²).

- **Interactive Calculator:** https://codeaustral-oss.github.io/electrical-load-calc/
- **Hands-on 3D Electrical Labs & Training:** [Cursalo](https://cursalo.com/)

## Files
- `latam-standards.json` — Combined standards + copper conductor ampacity dataset
- `latam-standards.csv` — Country-by-country nominal voltages, frequency, max voltage-drop limits, and RCD thresholds
- `copper-ampacity-b1.csv` — Copper PVC 70 °C Method B1 ampacity and standard circuit-breaker pairings
- `validate_dataset.py` — Zero-dependency Python validator for schema checks, JSON/CSV parity, and `source`/`edition` provenance metadata
- `tests/test_validate_dataset.py` — Regression tests using synthetic fixtures and read-only checks on the dataset

## Validation & Tests

Requires Python 3 (standard library only):

```bash
# Check schema and JSON-to-CSV parity (prints provenance warnings if source/edition are absent)
python3 validate_dataset.py

# Fail if any standard record or latam-standards.csv is missing non-empty source/edition fields
python3 validate_dataset.py --require-provenance

# Machine-readable JSON output
python3 validate_dataset.py --require-provenance --json

# Run regression tests (synthetic fixtures + read-only dataset checks)
python3 -m unittest discover -s tests -v
```

Currently, the 8 records in `latam-standards.json` and `latam-standards.csv` do not include `source` or `edition` metadata, so `--require-provenance` exits `1` and reports all 18 missing provenance items (2 fields across 8 JSON records plus 2 missing CSV columns).

## License
MIT — CodeAustral LLC
