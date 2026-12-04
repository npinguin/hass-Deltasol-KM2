"""Regression for exact source-to-HACS artifact verification."""

import subprocess
import tempfile
import unittest
import warnings
from pathlib import Path
from zipfile import ZipFile

from verify_qualified_package import ROOT, verify


class PackageProofTests(unittest.TestCase):
    def test_native_proof_depends_on_actual_execution_inputs(self):
        script = Path(__file__).with_name("qualify_phase.sh").resolve()
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            subprocess.run(["git", "init", "-q"], cwd=root, check=True)
            names = (
                "README.md",
                "docs/RESOL_BX_PLUS_RESEARCH.md",
                "custom_components/deltasol/__init__.py",
                "tests/test_parameters.py",
                "tests/qualification-inputs.json",
                ".github/workflows/publish-validated.yml",
                "hacs.json",
            )
            for name in names:
                path = root / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text("original", encoding="utf-8")

            def fingerprint():
                subprocess.run(["git", "add", "."], cwd=root, check=True)
                tree = subprocess.check_output(
                    ["git", "write-tree"], cwd=root, text=True
                ).strip()
                return subprocess.check_output(
                    ["bash", str(script), "native-inputs", tree],
                    cwd=root,
                    text=True,
                ).strip()

            baseline = fingerprint()
            self.assertRegex(baseline, r"^[0-9a-f]{64}$")
            for name in names[:2]:
                (root / name).write_text("documentation changed", encoding="utf-8")
                self.assertEqual(fingerprint(), baseline)
            for name in names[2:]:
                with self.subTest(input=name):
                    path = root / name
                    path.write_text("input changed", encoding="utf-8")
                    self.assertNotEqual(fingerprint(), baseline)
                    path.write_text("original", encoding="utf-8")
                    self.assertEqual(fingerprint(), baseline)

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
