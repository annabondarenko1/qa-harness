"""Collect fresh UI evidence from an isolated checkout of a clean local commit."""
import argparse
import hashlib
import json
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def utc():
    return datetime.now(timezone.utc).isoformat()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--git", default="git")
    args = parser.parse_args()

    def git(directory, *cmd):
        return subprocess.check_output([args.git, "-C", directory, *cmd], text=True).strip()

    def revision(directory):
        if git(directory, "status", "--porcelain"):
            raise RuntimeError("The working tree must be clean")
        return git(directory, "rev-parse", "HEAD"), git(directory, "rev-parse", "HEAD^{tree}")

    commit, tree = revision(ROOT)
    started = utc()
    with tempfile.TemporaryDirectory() as temp:
        checkout = Path(temp) / "qa-harness"
        subprocess.run([args.git, "clone", "--quiet", "--no-local", ROOT, checkout], check=True)
        if revision(checkout) != (commit, tree):
            raise RuntimeError("Cloned revision differs")
        subprocess.run([sys.executable, "tests/ui_browser_controls.py"], cwd=checkout, check=True)
        controls = checkout / "evidence/ui-control"
        for attempt in range(1, 4):
            job = subprocess.run([sys.executable, "tests/test_ui_opencode.py"], cwd=checkout)
            source = checkout / "evidence/ui-opencode.json"
            live = json.loads(source.read_text(encoding="utf-8"))
            if job.returncode != live["exit_code"] or job.returncode not in (0, 1, 2):
                raise RuntimeError("Live process and report disagree")
            if job.returncode == 2:
                shutil.copyfile(source, controls / f"live-blocked-{attempt}.json")
                if attempt < 3:
                    continue
            shutil.copyfile(source, controls / "live.json")
            break
        if revision(checkout) != (commit, tree) or revision(ROOT) != (commit, tree):
            raise RuntimeError("Working tree or revision changed during execution")
        files = {}
        for src in sorted(controls.rglob("*.json")):
            path = src.relative_to(checkout)
            dest = ROOT / path
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src, dest)
            files[path.as_posix()] = hashlib.sha256(dest.read_bytes()).hexdigest()
        provenance = dict(commit=commit, tree=tree, started_at_utc=started,
                          finished_at_utc=utc(), files=files,
                          live_exit_code=job.returncode)
        (ROOT / "evidence/ui-control/provenance.json").write_text(
            json.dumps(provenance, indent=2) + "\n", encoding="utf-8")
        print(f"Recorded {len(files)} artifacts for {commit}; live exit {job.returncode}")


if __name__ == "__main__":
    main()
