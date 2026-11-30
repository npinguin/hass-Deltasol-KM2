"""Verify the public HACS archive contains exactly the tracked source bytes."""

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


if __name__ == "__main__":
    verify(sys.argv[1], Path.cwd())
    print("Exact qualified HACS package inventory and source bytes PASS")
