# Copyright 2026 YUZUKI. Licensed under the Apache License, Version 2.0.
# SPDX-License-Identifier: Apache-2.0
"""外付けの重みの API(GET /api/storage・POST /api/storage/check・POST /api/storage/relocalize・/api/status の storage)と、
仕事に要る組の伝え方(Handler.needs → Operation.needs)、同梱 LLM の置き場所、「ローカルに入れ直す」の導入役。子プロセスは偽物。"""
import asyncio
import functools
import tempfile
import threading
import types
import unittest
from pathlib import Path
from unittest import mock

from fastapi.testclient import TestClient

from studio import llm as llm_mod
from studio import main, mvinstall, storage
from studio.components import get_spec
from studio.config import Settings
from studio.handlers import h3 as h3h
from studio.handlers import mv as mvh
from studio.handlers import short as shorth
from studio.jobs import Handler, Job
from studio.scheduler import Scheduler
from tests.test_jobs import FakeSched, JobsBase, make_handler

EN = {"Accept-Language": "en"}
GiB = 1024 ** 3


class FakeProc:
    def __init__(self):
        self.pid, self.gate = 77, threading.Event()
        self.stdout = self
        self._lines = [b">>> h3: \xe7\x92\xb0\xe5\xa2\x83\n"]

    def readline(self):
        if self._lines:
            return self._lines.pop(0)
        self.gate.wait(5)
        return b""

    def wait(self):
        return 0


class StorageApiTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.ext, self.hot = self.root / "ext", self.root / "hot"
        storage._connected_cache.clear()
        self.addCleanup(storage._connected_cache.clear)
        conf = {"external_dir": str(self.ext), "hot_dir": str(self.hot), "placement": {"h3": "external", "llm": "external"}}
        p = mock.patch.object(main.settings, "storage", conf)
        p.start()
        self.addCleanup(p.stop)
        self.saved = {k: getattr(main.app.state, k, None) for k in ("sched", "storage", "installers", "llm", "monitor", "jobs", "storage_last")}
        self.addCleanup(lambda: [setattr(main.app.state, k, v) for k, v in self.saved.items()])
        specs = {"h3": get_spec("h3", main.settings), "ace": get_spec("ace", main.settings)}
        self.st = storage.Storage(main.settings, vram_mib=lambda: 8192, ram_bytes=lambda: 16 * GiB, plat="linux")
        main.app.state.sched = self.sched = Scheduler(specs, storage=self.st)
        main.app.state.storage = self.st
        main.app.state.installers = {}
        main.app.state.storage_last = None
        main.app.state.llm = types.SimpleNamespace(running=lambda: False, panel=lambda: {"label": "同梱 LLM",
                                                                                          "storage": storage.simple_state("llm", main.settings)})
        main.app.state.monitor = types.SimpleNamespace(snapshot=lambda: {"gpu": None, "ram": None, "shared_gpu_mib": None, "warning": None})
        main.app.state.jobs = types.SimpleNamespace(done_counter=0, lane_status=lambda: {})
        self.procs = []

        def popen(argv, **kw):
            self.procs.append((argv, FakeProc()))
            return self.procs[-1][1]
        p = mock.patch.object(main.mvinstall, "ToolsInstaller", functools.partial(mvinstall.ToolsInstaller, popen=popen))
        p.start()
        self.addCleanup(p.stop)
        self.client = TestClient(main.app)

    def test_get_and_check_follow_the_marker(self):
        js = self.client.get("/api/storage").json()
        self.assertEqual(set(js), {"mode", "external_dir", "connected", "hot_dir", "hot_limit_gb", "hot_used_gb", "staged", "missing",
                                   "relocalizing", "progress_text", "error"})
        self.assertEqual((js["mode"], js["connected"], js["relocalizing"], js["hot_used_gb"]), ("external", False, None, 0))
        self.assertEqual(js["hot_limit_gb"], 20.0)
        self.assertEqual([m["component"] for m in js["missing"]], ["h3", "llm"])
        self.assertEqual(js["missing"][0], {"component": "h3", "label": "MiniMax-H3(動画・静止画)", "size_gb": 100})
        en = self.client.get("/api/storage", headers=EN).json()
        self.assertEqual([m["label"] for m in en["missing"]], ["MiniMax-H3 (video / stills)", "Bundled LLM"])
        storage.write_marker(self.ext)
        js = self.client.post("/api/storage/check").json()
        self.assertEqual((js["connected"], js["missing"]), (True, []))

    def test_status_carries_the_storage_state_per_component_and_for_the_llm(self):
        js = self.client.get("/api/status").json()
        msg = f"外付けの SSD({self.ext})がつながっていません"
        self.assertEqual(js["components"]["h3"]["storage"], {"state": "missing", "message": msg})
        self.assertIsNone(js["components"]["ace"]["storage"])                 # 内蔵のエンジン
        self.assertEqual(js["llm"]["storage"], {"state": "missing", "message": msg})
        en = self.client.get("/api/status", headers=EN).json()
        self.assertEqual(en["components"]["h3"]["storage"]["message"], f"The external SSD ({self.ext}) is not connected")

    def test_check_clears_the_engine_error_after_reconnecting(self):
        c = self.sched.comps["h3"]
        self.sched._set(c, "error", str(storage.missing_job_message(main.settings)))
        self.client.post("/api/storage/check")
        self.assertEqual(c.state, "error")                                      # まだ外れている
        storage.write_marker(self.ext)
        self.client.post("/api/storage/check")
        self.assertEqual((c.state, c.last_error), ("stopped", None))

    def test_relocalize_needs_confirm_runs_setup_and_refuses_while_running(self):
        r = self.client.post("/api/storage/relocalize", json={"component": "h3"})
        self.assertEqual((r.status_code, r.json()["detail"]), (400, "内蔵に取り直すには確認(confirm)が必要です"))
        self.assertEqual(self.client.post("/api/storage/relocalize", json={"component": "nope", "confirm": True}).status_code, 400)
        r = self.client.post("/api/storage/relocalize", json={"component": "ace", "confirm": True})
        self.assertEqual((r.status_code, r.json()["detail"]), (400, "ACE-Step(音楽) の重みはもう内蔵に置いています"))
        reloaded = threading.Event()

        def fake_reload(cfg):
            cfg.storage = {**cfg.storage, "placement": {"llm": "external"}}      # setup が h3 = "local" を書いた
            reloaded.set()
            return Settings({"components": {"h3": {"env": {"H3_PROFILE": "8gb"}}}}, self.root)
        with mock.patch.object(main.storage_mod, "reload", fake_reload):
            r = self.client.post("/api/storage/relocalize", json={"component": "h3", "confirm": True})
            self.assertEqual(r.status_code, 202)
            self.assertEqual(r.json()["relocalizing"], "h3")
            argv = self.procs[0][0]
            self.assertEqual(argv[2:], ["--only", "h3", "--storage", "local", "--yes"])      # 重みを取るので --no-models は付けない
            r = self.client.post("/api/storage/relocalize", json={"component": "llm", "confirm": True})
            self.assertEqual(r.status_code, 409)
            self.assertEqual(r.json()["detail"], "MiniMax-H3(動画・静止画)の重みを入れている最中です。終わるまでお待ちください")
            self.assertEqual(self.client.post("/api/storage/relocalize", json={"component": "llm", "confirm": True}, headers=EN).json()["detail"],
                             "Installing the MiniMax-H3 (video / stills) weights. Please wait until it finishes")
            inst = main.app.state.installers["storage-h3"]
            self.procs[0][1].gate.set()
            inst._thread.join(5)
            self.assertTrue(reloaded.is_set())
        js = self.client.get("/api/storage").json()
        self.assertIsNone(js["relocalizing"])
        self.assertIsNone(js["error"])
        self.assertEqual(storage.placement("h3", main.settings), "local")
        self.assertEqual(self.sched.comps["h3"].spec.extra_env, {"H3_PROFILE": "8gb"})       # 読み直した env

    def test_relocalize_refuses_a_running_engine_and_reports_failures(self):
        c = self.sched.comps["h3"]
        c.proc, c.state = object(), "ready"
        r = self.client.post("/api/storage/relocalize", json={"component": "h3", "confirm": True})
        self.assertEqual((r.status_code, r.json()["detail"]), (409, "MiniMax-H3(動画・静止画) が動いています。止めてから入れ直してください"))
        c.proc, c.state = None, "stopped"
        main.app.state.llm = types.SimpleNamespace(running=lambda: True, panel=lambda: {})
        self.assertEqual(self.client.post("/api/storage/relocalize", json={"component": "llm", "confirm": True}).status_code, 409)
        main.app.state.llm = types.SimpleNamespace(running=lambda: False, panel=lambda: {})
        r = self.client.post("/api/storage/relocalize", json={"component": "llm", "confirm": True})
        self.assertEqual(r.status_code, 202)
        inst = main.app.state.installers["storage-llm"]
        inst.proc.wait = lambda: 1                                           # setup が失敗した
        self.procs[-1][1].gate.set()
        inst._thread.join(5)
        js = self.client.get("/api/storage").json()
        self.assertEqual(js["error"], "同梱 LLMの重みを入れられませんでした(終了コード 1)。logs/storage-llm-install.log を見てください")
        self.assertEqual(storage.placement("llm", main.settings), "external")        # 失敗したら置き場所は変えない


class InstallerVariantTest(unittest.TestCase):
    def test_storage_command_label_and_done_hook(self):
        self.assertEqual(mvinstall.command_for("storage-h3", ("--storage", "local"), only="h3", models=True)[2:],
                         ["--only", "h3", "--storage", "local"])
        self.assertEqual(mvinstall.command_for("mvtools")[2:], ["--only", "mvtools", "--no-models"])
        self.assertEqual(mvinstall.label_of("storage-h3image"), "MiniMax-H3-Image(画像)の重み")
        seen = []
        proc = FakeProc()
        proc.gate.set()
        with tempfile.TemporaryDirectory() as d:
            inst = mvinstall.ToolsInstaller("storage-ace", popen=lambda argv, **kw: proc, log_path=Path(d) / "x.log", only="ace", models=True,
                                            on_done=lambda rc: seen.append((rc, inst.installing)))
            inst.start()
            inst._thread.join(5)
        self.assertEqual(seen, [(0, True)])               # 終わったと見える前に呼ぶ(画面は installing が外れたのを終わりと見る)
        self.assertFalse(inst.installing)


class NeedsTest(JobsBase):
    async def test_the_handlers_needs_reach_the_operation(self):
        sched = FakeSched()
        runner, _ = self.make(sched, make_handler([], needs=lambda job, ctx: "ref"))
        job = runner.submit("image", "h3image.t2i", {})
        await self.wait_for(job, "completed")
        self.assertEqual(sched.ops[0].needs, "ref")

    async def test_a_failing_needs_falls_back_to_the_default_set(self):
        sched = FakeSched()
        runner, _ = self.make(sched, make_handler([], needs=lambda job, ctx: 1 / 0))
        job = runner.submit("image", "h3image.t2i", {})
        await self.wait_for(job, "completed")
        self.assertIsNone(sched.ops[0].needs)

    def test_handlers_pick_base_or_ref(self):
        job = lambda kind, **p: Job(id="j", tab="video", kind=kind, params=p)
        self.assertEqual([h3h.needs(job(k), None) for k in ("h3.t2va", "h3.fl2va", "h3.t2i", "h3.ref2va", "h3.ref2i")],
                         ["base", "base", "base", "ref", "ref"])
        self.assertEqual(mvh.HANDLERS["mv.scene"].needs(job("mv.scene"), None), "ref")
        from studio.handlers import h3image as imgh
        self.assertEqual(imgh.needs(job("h3image.t2i", steps=3), None), 3)
        self.assertIsNone(imgh.needs(job("h3image.t2i", steps=None), None))
        scenes = [{"index": 1, "refs": [0]}, {"index": 2, "refs": [], "speech": True}, {"index": 3, "refs": []}]

        def ctx(timeline, voiceover=False):
            proj = {"id": "p", "params": {"timeline": timeline, "voiceover": voiceover}, "scenes": scenes}
            return types.SimpleNamespace(ledger=types.SimpleNamespace(get_mv_project=lambda pid: proj))
        need = lambda i, *a: shorth.scene_needs(job("short.scene", project_id="p", scene=i), ctx(*a))
        self.assertEqual([need(1, "music"), need(2, "speech"), need(2, "speech", True), need(3, "speech"), need(2, "music")],
                         ["ref", "ref", "base", "base", "base"])
        self.assertIs(shorth.HANDLERS["short.scene"].needs, shorth.scene_needs)


class LlmStorageTest(unittest.IsolatedAsyncioTestCase):
    async def test_tools_dir_moves_to_the_store_and_a_missing_store_is_reported(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            storage._connected_cache.clear()
            cfg = Settings({"llm": {"tools_dir": str(root / "tools")}, "components": {"ace": {"dir": str(root / "ace")}, "h3": {"dir": str(root / "h3")}},
                            "storage": {"external_dir": str(root / "ext"), "placement": {"llm": "external"}}}, root)
            self.assertEqual(llm_mod.tools_dir_of(cfg), root / "ext" / "llm")
            self.assertEqual(llm_mod.tools_dir_of(Settings({"llm": {"tools_dir": "x"}}, root)), root / "x")
            llm = llm_mod.Llm(cfg)
            with mock.patch.object(llm_mod, "use_gpu", lambda mode: False), mock.patch.object(llm_mod, "download_model") as dl:
                with self.assertRaises(llm_mod.LlmError) as cm:
                    await llm._start()
            dl.assert_not_called()                                    # つながっていない場所には取りに行かない
            self.assertEqual(cm.exception.message, f"外付けの SSD({root / 'ext'})がつながっていません")
            self.assertEqual(llm.panel()["storage"]["state"], "missing")
            self.assertFalse((root / "ext").exists())
            storage._connected_cache.clear()


if __name__ == "__main__":
    unittest.main()
