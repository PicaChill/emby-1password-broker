from __future__ import annotations

import importlib.util
import tempfile
import unittest
import zipfile
from pathlib import Path


SCRIPT = Path(__file__).parents[1] / "scripts" / "create-portable-zip.py"
SPEC = importlib.util.spec_from_file_location("create_portable_zip", SCRIPT)
assert SPEC is not None and SPEC.loader is not None
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)


class PortableZipTests(unittest.TestCase):
    def test_members_are_sorted_posix_paths_under_one_top_level(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / "Bundle Name"
            (source / "nested").mkdir(parents=True)
            (source / "z.txt").write_text("last", encoding="utf-8")
            (source / "nested" / "a.bin").write_bytes(b"\x00\xffbinary")
            output = root / "candidate.zip"

            names = MODULE.create_portable_zip(source, output)

            self.assertEqual(
                names,
                ["Bundle Name/nested/a.bin", "Bundle Name/z.txt"],
            )
            self.assertTrue(all("\\" not in name for name in names))
            with zipfile.ZipFile(output) as archive:
                self.assertEqual(archive.namelist(), names)
                self.assertEqual(archive.read(names[0]), b"\x00\xffbinary")

    def test_rejects_empty_source(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / "empty"
            source.mkdir()
            with self.assertRaisesRegex(ValueError, "contains no files"):
                MODULE.create_portable_zip(source, root / "candidate.zip")

    def test_rejects_output_inside_source(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            source = Path(temp) / "bundle"
            source.mkdir()
            (source / "file.txt").write_text("data", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "outside"):
                MODULE.create_portable_zip(source, source / "candidate.zip")
