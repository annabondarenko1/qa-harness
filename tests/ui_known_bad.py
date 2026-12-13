"""Verify the OpenCode UI test's comparison logic against a clean fixture and mutations."""
import json
from decimal import Decimal
from pathlib import Path

import yaml

from test_ui_opencode import expected_state, observation

ROOT = Path(__file__).resolve().parents[1]


def main():
    cases = yaml.safe_load((ROOT / "known-bad/ui.yaml").read_text(encoding="utf-8"))
    fixture = json.loads((ROOT / cases["fixture"]).read_text(encoding="utf-8"))
    expected = expected_state({k: Decimal(v) for k, v in fixture["prices"].items()},
                              fixture["quantities"])
    clean = {k: Decimal(v) if isinstance(expected[k], Decimal) else v
             for k, v in fixture["observed"].items()}
    report = {"observations": []}
    observation(report, "clean", expected, clean, [])
    if report["observations"][-1]["differences"]:
        raise AssertionError("Clean cart was rejected")
    print("PASS clean")
    for case in cases["cases"]:
        key = case["field"]
        convert = Decimal if isinstance(expected[key], Decimal) else type(expected[key])
        value = convert(case["value"])
        observation(report, key, expected, {**clean, key: value}, [])
        mismatch = {"field": key, "expected": convert(case["expected"]), "actual": value}
        if report["observations"][-1]["differences"] != [mismatch]:
            raise AssertionError(f"Wrong diagnostic for {key}")
        print(f"DETECTED {key}: expected={mismatch['expected']} actual={value}")


if __name__ == "__main__":
    main()
