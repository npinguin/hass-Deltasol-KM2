"""Verify the public HACS archive contains exactly the tracked source bytes."""

import hashlib
import json
import subprocess
import sys
from pathlib import Path
from zipfile import ZipFile

ROOT = "custom_components/deltasol/"


def verify(package, root):
    """Do not accept an extra, missing, duplicate or modified archive member."""
    tracked = (
        subprocess.check_output(["git", "ls-files", "-z", ROOT, "LICENSE"], cwd=root)
        .decode()
        .split("\0")
    )
    expected = {
        name.removeprefix(ROOT): root / name
        for name in tracked
        if name and not name.endswith(".pyc") and "__pycache__" not in name
    }
    with ZipFile(package) as archive:
        files = [
            member.filename for member in archive.infolist() if not member.is_dir()
        ]
        if len(files) != len(set(files)) or set(files) != set(expected):
            raise ValueError("Archive inventory differs from tracked source")
        for name, path in expected.items():
            if archive.read(name) != path.read_bytes():
                raise ValueError(f"Archive bytes differ from source: {name}")


def verify_developer_proof(
    package, proof_path, repository, head, base, tree, pr, run_id, attempt, mode, level
):
    """Release eligibility: exact completed development receipt and artifact bytes."""
    proof = json.loads(proof_path.read_text(encoding="utf-8"))
    expected = {
        "kind": "developer_acceptance",
        "level": level,
        "mode": mode,
        "repository": repository,
        "head": head,
        "base": base,
        "tree": tree,
        "pr": int(pr),
        "run_id": int(run_id),
        "attempt": int(attempt),
        "sha256": hashlib.sha256(package.read_bytes()).hexdigest(),
    }
    if (mode, level) not in {
        ("full", "full_packaged_lifecycle"),
        ("existing", "full_packaged_lifecycle"),
        ("basic", "basic_source_regression"),
    }:
        raise ValueError("Invalid developer acceptance level or mode")
    if mode != "basic":
        expected["archive_comparison"] = "complete"
    for key, value in expected.items():
        if type(proof.get(key)) is not type(value) or proof.get(key) != value:
            raise ValueError(
                f"Developer evidence differs from release candidate: {key}"
            )


if __name__ == "__main__":
    package = Path(sys.argv[1])
    verify(package, Path.cwd())
    if len(sys.argv) > 2:
        if sys.argv[2] != "--developer-proof":
            raise ValueError("Unknown verification option")
        verify_developer_proof(package, Path(sys.argv[3]), *sys.argv[4:])
    print("Exact qualified HACS package inventory and source bytes PASS")
