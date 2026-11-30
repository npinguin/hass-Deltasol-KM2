"""Regression for exact source-to-HACS artifact verification."""

import subprocess
import tempfile
import unittest
import warnings
from pathlib import Path
from zipfile import ZipFile

from verify_qualified_package import ROOT, verify


class PackageProofTests(unittest.TestCase):
    def test_exact_and_rejected_archive_members(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / ROOT
            source.mkdir(parents=True)
            (source / "manifest.json").write_text('{"version":"1.2.20"}')
            (root / "LICENSE").write_text("license")
            subprocess.run(["git", "init", "-q"], cwd=root, check=True)
            subprocess.run(["git", "add", "."], cwd=root, check=True)
            correct = [
                ("manifest.json", b'{"version":"1.2.20"}'),
                ("LICENSE", b"license"),
            ]
            package = root / "candidate.zip"

            def build(members):
                with ZipFile(package, "w") as archive:
                    for name, content in members:
                        archive.writestr(name, content)

            build(correct)
            verify(package, root)
            for members in (
                correct[:-1],
                [("manifest.json", b"changed"), correct[1]],
                [*correct, ("unexpected", b"extra")],
                [*correct, correct[0]],
            ):
                with self.subTest(members=members), warnings.catch_warnings():
                    warnings.simplefilter("ignore", UserWarning)
                    build(members)
                    with self.assertRaises(ValueError):
                        verify(package, root)
