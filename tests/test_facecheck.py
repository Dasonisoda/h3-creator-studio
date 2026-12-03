# Copyright 2026 YUZUKI. Licensed under the Apache License, Version 2.0.
# SPDX-License-Identifier: Apache-2.0
"""顔照合(studio/facecheck.py)の検査: 判定の規則と、計算役の呼び方(計算役そのものは insightface が要るので偽物にする)。"""
import json
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

from studio import config, facecheck


class VerdictTest(unittest.TestCase):
    def test_thresholds(self):
        self.assertEqual(facecheck.verdict(0.61, True, 6), "same")
        self.assertEqual(facecheck.verdict(0.45, True, 6), "same")
        self.assertEqual(facecheck.verdict(0.3, True, 6), "uncertain")
        self.assertEqual(facecheck.verdict(0.25, True, 6), "different")
        self.assertEqual(facecheck.verdict(0.1, True, 6), "different")
        self.assertEqual(facecheck.verdict(None, True, 0), "no_face")
        self.assertEqual(facecheck.verdict(0.9, False, 6), "no_reference_face")     # 参照に顔が無ければ数値は意味を持たない


class WorkerCallTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.settings = types.SimpleNamespace(root=self.tmp, facecheck={**config.FACECHECK_DEFAULTS})

    def test_python_path_and_availability(self):
        self.assertEqual(facecheck.python_path(self.settings, "linux"), self.tmp / "components" / "facecheck" / ".venv" / "bin" / "python")
        self.assertEqual(facecheck.python_path(self.settings, "win32"), self.tmp / "components" / "facecheck" / ".venv" / "Scripts" / "python.exe")
        self.assertFalse(facecheck.available(self.settings))
        self.settings.facecheck["python"] = str(self.tmp / "py")
        self.assertFalse(facecheck.available(self.settings))
        (self.tmp / "py").write_text("")
        self.assertTrue(facecheck.available(self.settings))
        self.assertEqual(facecheck.status(self.settings)["same"], facecheck.SAME)

    def test_check_scenes_maps_worker_output(self):
        (self.tmp / "py").write_text("")
        self.settings.facecheck["python"] = str(self.tmp / "py")
        out = {"reference": {"found": True, "faces": 1},
               "videos": [{"path": "a.mp4", "frames": 6, "found": 6, "sims": [0.5, 0.62, 0.4, 0.55, 0.58, 0.6], "max": 0.62, "mean": 0.54, "multi": 0},
                          {"path": "b.mp4", "frames": 6, "found": 4, "sims": [None, 0.1, 0.12, None, 0.08, 0.11], "max": 0.12, "mean": 0.1, "multi": 1}]}
        calls = []

        def fake_run(argv, **kw):
            calls.append(argv)
            return types.SimpleNamespace(returncode=0, stdout="model loaded\n" + json.dumps(out), stderr="")
        with mock.patch.object(facecheck.subprocess, "run", fake_run):
            res = facecheck.check_scenes(Path("ref.png"), [(1, Path("a.mp4")), (3, Path("b.mp4"))], 6, self.settings)
        self.assertEqual(calls[0][:3], [str(self.tmp / "py"), str(facecheck.WORKER), "compare"])
        self.assertEqual(calls[0][3:6], ["ref.png", "a.mp4", "b.mp4"])
        self.assertEqual([(s["index"], s["verdict"], s["sim_max"]) for s in res["scenes"]], [(1, "same", 0.62), (3, "different", 0.12)])
        self.assertEqual(res["scenes"][1]["multi"], 1)
        self.assertEqual(res["thresholds"], {"same": facecheck.SAME, "different": facecheck.DIFFERENT})

    def test_worker_failures_become_runtime_errors(self):
        (self.tmp / "py").write_text("")
        self.settings.facecheck["python"] = str(self.tmp / "py")
        with mock.patch.object(facecheck.subprocess, "run", lambda *a, **k: types.SimpleNamespace(returncode=1, stdout="", stderr="boom\nImportError: insightface")):
            with self.assertRaises(RuntimeError) as cm:
                facecheck.run_worker(Path("r.png"), [Path("a.mp4")], 6, self.settings)
        self.assertIn("insightface", str(cm.exception))
        with mock.patch.object(facecheck.subprocess, "run", lambda *a, **k: types.SimpleNamespace(returncode=0, stdout=json.dumps({"error": "参照画像を読めません: r.png"}), stderr="")):
            with self.assertRaises(RuntimeError) as cm:
                facecheck.run_worker(Path("r.png"), [Path("a.mp4")], 6, self.settings)
        self.assertIn("参照画像", str(cm.exception))
        self.settings.facecheck["python"] = str(self.tmp / "missing")
        with self.assertRaises(RuntimeError) as cm:
            facecheck.run_worker(Path("r.png"), [Path("a.mp4")], 6, self.settings)
        self.assertIn("setup --only facecheck", str(cm.exception))

    def test_install_steps(self):
        steps = facecheck.install_steps(self.settings, "linux")
        self.assertEqual(len(steps), 2)
        self.assertEqual(steps[0][1][:2], ["uv", "venv"])
        self.assertIn("insightface==0.7.3", steps[1][1])


if __name__ == "__main__":
    unittest.main()
