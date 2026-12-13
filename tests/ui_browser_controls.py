"""Run the byte-identical generated test against clean and stale-counter HTML in Edge."""
import hashlib
import json
import runpy
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

from playwright.sync_api import Browser


ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "tests/test_ui_opencode.py"
TEMPLATE = ROOT / "fixtures/ui-cart.html"
OUTPUT = ROOT / "evidence/ui-control"
CASES = {"clean": 0, "stale-counter": 1}
PAGES = ["https://demo.yupe.ru/store/smartfony", "https://demo.yupe.ru/cart"]
STEPS = ["initial", "A+", "B+", "A−", "B−"]


def run_child(case, isolated_source):
    """Replace only the page transport; run the original script's __main__ and exit code."""
    html = TEMPLATE.read_text(encoding="utf-8").replace(
        "__STALE_SUMMARY__", "true" if case == "stale-counter" else "false")
    make_context = Browser.new_context
    requests_seen = []

    def serve(route):
        requests_seen.append(route.request.url)
        if route.request.url in PAGES and route.request.method == "GET":
            route.fulfill(status=200, content_type="text/html; charset=utf-8", body=html)
        else:
            route.abort()

    def with_fixture(browser, **options):
        context = make_context(browser, service_workers="block", **options)
        context.route("**/*", serve)
        return context

    with patch.object(Browser, "new_context", with_fixture):
        try:
            runpy.run_path(str(isolated_source), run_name="__main__")
        finally:
            (isolated_source.parents[1] / "requests.json").write_text(
                json.dumps(requests_seen, indent=2), encoding="utf-8")


def verify(case, code, report, requests_seen):
    if not all(url in requests_seen for url in PAGES):
        raise ValueError(f"{case}: fixture pages were not both served")
    if (code != CASES[case] or report["exit_code"] != code or report["failure"] or
            report["source_sha256"] != hashlib.sha256(SOURCE.read_bytes()).hexdigest()):
        raise ValueError(f"{case}: exit code, source, or infrastructure failure; see report")
    observations = report["observations"]
    if [v["step"] for v in observations] != STEPS or any(v["issues"] for v in observations):
        raise ValueError(f"{case}: incomplete browser scenario")
    for step, wanted in zip(observations, [2, 3, 4, 3, 2]):
        diffs = []
        if case == "stale-counter" and wanted != 2:
            diffs = [{"field": "total_count", "expected": wanted, "actual": 2}]
        if step["expected"]["total_count"] != wanted or step["differences"] != diffs:
            raise ValueError(f"{case}: unexpected diagnostics after {step['step']}")


def main():
    OUTPUT.mkdir(parents=True, exist_ok=True)
    for case in CASES:
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "tests" / SOURCE.name
            source.parent.mkdir()
            shutil.copyfile(SOURCE, source)
            job = subprocess.run([sys.executable, __file__, "--case", case, str(source)])
            original = Path(tmp) / "evidence/ui-opencode.json"
            target = OUTPUT / case
            target.mkdir(exist_ok=True)
            shutil.copyfile(original, target / "ui-opencode.json")
            requests_seen = json.loads((Path(tmp) / "requests.json").read_text(encoding="utf-8"))
            report = json.loads(original.read_text(encoding="utf-8"))
            (target / "process.json").write_text(json.dumps({
                "fixture": "fixtures/ui-cart.html", "case": case,
                "requests_intercepted": requests_seen,
                "process_exit_code": job.returncode,
                "source_sha256": report["source_sha256"],
            }, indent=2), encoding="utf-8")
            verify(case, job.returncode, report, requests_seen)
            print(f"{case}: process exit {job.returncode}; all 5 observations verified", flush=True)


if __name__ == "__main__":
    if len(sys.argv) == 4 and sys.argv[1] == "--case" and sys.argv[2] in CASES:
        run_child(sys.argv[2], Path(sys.argv[3]))
    else:
        main()
