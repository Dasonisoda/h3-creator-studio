# Copyright 2026 YUZUKI. Licensed under the Apache License, Version 2.0.
# SPDX-License-Identifier: Apache-2.0
import tempfile
import unittest
from pathlib import Path

from studio import edition
from studio.config import Settings


def _settings(root: Path, data: dict = None) -> Settings:
    return Settings(dict(data or {}), root)


class EditionTest(unittest.TestCase):
    def test_full_by_default(self):
        with tempfile.TemporaryDirectory() as d:
            cfg = _settings(Path(d))
            self.assertEqual(edition.name(cfg), "full")
            self.assertEqual(edition.app_name(cfg), "YUZU Creator Studio")
            self.assertEqual(edition.engine("image", cfg), "h3image")
            self.assertEqual(edition.engine("music", cfg), "ace")
            self.assertFalse(edition.info(cfg)["marker"])

    def test_marker_file_makes_lite(self):
        with tempfile.TemporaryDirectory() as d:
            cfg = _settings(Path(d))
            edition.set_marker(Path(d), True)
            self.assertTrue(edition.is_lite(cfg))
            self.assertEqual(edition.app_name(cfg), "YUZU Creator Studio Lite")
            self.assertEqual(edition.info(cfg)["engines"], {"image": "sdcpp", "music": "acecpp"})
            edition.set_marker(Path(d), False)
            self.assertEqual(edition.name(cfg), "full")

    def test_config_wins_over_marker_and_picks_engines(self):
        with tempfile.TemporaryDirectory() as d:
            edition.set_marker(Path(d), True)
            cfg = _settings(Path(d), {"edition": {"lite": "false", "music": "acecpp", "image": "bogus"}})
            self.assertEqual(edition.name(cfg), "full")              # 設定の lite = false が目印より勝つ
            self.assertEqual(edition.engine("music", cfg), "acecpp")  # 版と違う部品を選べる
            self.assertEqual(edition.engine("image", cfg), "h3image") # 不正な名前は版の既定


if __name__ == "__main__":
    unittest.main()
