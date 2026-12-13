"""Package or verify evidence for the checked-out Git revision."""
import argparse
import hashlib
import json
import os
import subprocess
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile


ROOT = Path(__file__).resolve().parents[1]
MANIFEST = "evidence/manifest.json"
PROVENANCE = "evidence/ui-control/provenance.json"
DEFAULT_ARCHIVE = ROOT.parent / "qa-harness-evidence.zip"
CONTROL_OUTPUTS = {
    f"evidence/ui-control/{case}/{name}"
    for case in ("clean", "stale-counter")
    for name in ("ui-opencode.json", "process.json")
}


def revision(git):
    def run(*args):
        return subprocess.check_output([git, *args], cwd=ROOT, text=True).strip()

    if run("status", "--porcelain", "--untracked-files=all"):
        raise ValueError("Commit or set aside working-tree changes first")
    if run("ls-files", "--", "evidence"):
        raise ValueError("evidence/ must not be tracked")
    return {"commit": run("rev-parse", "HEAD"), "tree": run("rev-parse", "HEAD^{tree}")}


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def file_metadata(digests, attestation, rev):
    if any(attestation.get(key) != value for key, value in rev.items()):
        raise ValueError("The recorded run belongs to another commit or tree")
    start, end = [datetime.fromisoformat(attestation[key]) for key in
                  ("started_at_utc", "finished_at_utc")]
    if start.tzinfo is None or end.tzinfo is None or end < start:
        raise ValueError("Invalid run interval in provenance.json")
    fresh = attestation["files"]
    if not isinstance(fresh, dict) or not CONTROL_OUTPUTS.issubset(fresh):
        raise ValueError("Missing clean or known-bad run evidence in provenance.json")
    for name, digest in fresh.items():
        if name in (PROVENANCE, MANIFEST) or name not in digests or digests[name] != digest:
            raise ValueError(f"Fresh evidence does not match the recorded run: {name}")
    files = {}
    for name, digest in sorted(digests.items()):
        role = "archived_snapshot"
        if name == PROVENANCE:
            role = "run_attestation"
        elif name in fresh:
            role = "produced_on_commit"
        files[name] = {"sha256": digest, "role": role}
    return files


def verify(archive, rev):
    with ZipFile(archive) as z:
        names = z.namelist()
        if len(set(names)) != len(names) or z.testzip() is not None:
            raise ValueError("Archive contains duplicate or corrupt entries")
        for name in names:
            if (not name.startswith("evidence/") or "\\" in name
                    or any(p in {"", ".", ".."} for p in name.split("/"))):
                raise ValueError(f"Unexpected archive path: {name}")
        manifest = json.loads(z.read(MANIFEST))
        digests = {name: sha256(z.read(name)) for name in names if name != MANIFEST}
        attestation = json.loads(z.read(PROVENANCE))
        if manifest["git"] != rev or manifest["files"] != file_metadata(digests, attestation, rev):
            raise ValueError("Manifest does not match the archive or checked-out revision")


def package(output, rev):
    evidence = ROOT / "evidence"
    if output.is_relative_to(evidence):
        raise ValueError("Choose an archive path outside evidence/")
    payload = {}
    for path in sorted(evidence.rglob("*")):
        if path.is_symlink() or not path.resolve().is_relative_to(evidence.resolve()):
            raise ValueError(f"Unexpected linked evidence path: {path}")
        name = path.relative_to(ROOT).as_posix()
        if path.is_file() and name != MANIFEST:
            payload[name] = path.read_bytes()
    attestation = json.loads(payload[PROVENANCE])
    manifest = {
        "version": 1,
        "packaged_at_utc": datetime.now(timezone.utc).isoformat(),
        "git": rev,
        "run_attestation": PROVENANCE,
        "files": file_metadata({n: sha256(b) for n, b in payload.items()}, attestation, rev),
    }
    data = (json.dumps(manifest, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    with tempfile.NamedTemporaryFile(dir=output.parent, delete=False, suffix=".zip") as tmp:
        temporary = Path(tmp.name)
    try:
        with ZipFile(temporary, "w", ZIP_DEFLATED) as z:
            for name, content in payload.items():
                z.writestr(name, content)
            z.writestr(MANIFEST, data)
        verify(temporary, rev)
        os.replace(temporary, output)
        (ROOT / MANIFEST).write_bytes(data)
    finally:
        temporary.unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--git", default="git", help="Path to the Git executable")
    parser.add_argument("--archive", type=Path, default=DEFAULT_ARCHIVE)
    parser.add_argument("--verify", action="store_true", help="Verify an existing archive")
    args = parser.parse_args()
    rev = revision(args.git)
    output = args.archive.resolve()
    if args.verify:
        verify(output, rev)
    else:
        package(output, rev)
    print(f"Verified {output.name} at commit {rev['commit']}, tree {rev['tree']}")


if __name__ == "__main__":
    main()
