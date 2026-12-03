# Copyright 2026 YUZUKI. Licensed under the Apache License, Version 2.0.
# SPDX-License-Identifier: Apache-2.0
import importlib.util
import subprocess
import tempfile
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("make_release", ROOT / "scripts" / "make_release.py")
make_release = importlib.util.module_from_spec(spec)
spec.loader.exec_module(make_release)


class MakeReleaseTest(unittest.TestCase):
    def test_names_and_tag_version(self):
        self.assertEqual(make_release.archive_name("full", "1.5.0"), "yuzu-creator-studio-1.5.0.zip")
        self.assertEqual(make_release.archive_name("lite", "1.5.0"), "yuzu-creator-studio-lite-1.5.0.zip")
        self.assertEqual(make_release.ref_version("v1.5.0"), "1.5.0")
        self.assertIsNone(make_release.ref_version("HEAD"))

    def test_lite_zip_has_marker_and_readme(self):
        if subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True).returncode != 0:
            self.skipTest("git の checkout ではない")
        with tempfile.TemporaryDirectory() as d:
            (full, lite) = make_release.build("HEAD", Path(d), ("full", "lite"))
            with zipfile.ZipFile(lite) as z:
                names = z.namelist()
                prefix = names[0].split("/")[0]
                self.assertIn(f"{prefix}/LITE", names)
                self.assertIn(f"{prefix}/README-LITE.md", names)
                self.assertIn(f"{prefix}/setup.sh", names)
                self.assertIn(f"{prefix}/studio/lite_setup.py", names)
                self.assertFalse(any("/components/" in n or "/outputs/" in n for n in names))
                self.assertIn("ライト版", z.read(f"{prefix}/README-LITE.md").decode("utf-8"))
            with zipfile.ZipFile(full) as z:
                self.assertFalse(any(n.endswith("/LITE") for n in z.namelist()))


if __name__ == "__main__":
    unittest.main()
