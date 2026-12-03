# Copyright 2026 YUZUKI. Licensed under the Apache License, Version 2.0.
# SPDX-License-Identifier: Apache-2.0
import base64
import io
import json
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

import httpx
from PIL import Image

from studio import components
from studio.handlers import sdcpp
from studio.jobs import Ctx, Job, JobCancelled, JobFailed
from studio.ledger import Ledger


def png_bytes(size=(64, 48)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", size, (10, 120, 200)).save(buf, "PNG")
    return buf.getvalue()


class FakeServer:
    """sd-server の /sdcpp/v1 の代わり。状態の列を順に返す。"""

    def __init__(self, statuses, error=None):
        self.statuses, self.error = list(statuses), error
        self.submitted, self.cancels, self.polls = [], [], 0

    def __call__(self, req: httpx.Request) -> httpx.Response:
        path = req.url.path
        if req.method == "POST" and path == "/sdcpp/v1/img_gen":
            self.submitted.append(json.loads(req.content))
            return httpx.Response(202, json={"id": "job_1", "status": "queued", "poll_url": "/sdcpp/v1/jobs/job_1"})
        if req.method == "POST" and path == "/sdcpp/v1/jobs/job_1/cancel":
            self.cancels.append(1)
            return httpx.Response(200, json={"id": "job_1", "status": "cancelled"})
        if req.method == "GET" and path == "/sdcpp/v1/jobs/job_1":
            self.polls += 1
            st = self.statuses[min(self.polls - 1, len(self.statuses) - 1)]
            info = {"id": "job_1", "kind": "img_gen", "status": st, "result": None, "error": None, "progress": 0.5 if st == "generating" else 0}
            if st == "completed":
                info["result"] = {"output_format": "png", "images": [{"index": 0, "b64_json": base64.b64encode(png_bytes()).decode()}]}
            if st == "failed":
                info["error"] = {"code": "generation_failed", "message": self.error or "boom"}
            return httpx.Response(200, json=info)
        return httpx.Response(404, json={"error": path})


class SdcppHandlerTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.ledger = Ledger(self.root)
        self.addCleanup(self.ledger.close)
        p = mock.patch.object(sdcpp, "POLL_S", 0.01)
        p.start()
        self.addCleanup(p.stop)
        self.sched = types.SimpleNamespace(comps={"sdcpp": types.SimpleNamespace(spec=types.SimpleNamespace(base_url="http://sdcpp.test"))})

    def ctx(self, server):
        return Ctx(self.sched, self.ledger, self.root, transport=httpx.MockTransport(server))

    def ref(self) -> str:
        p = self.root / "uploads" / "r.png"
        p.parent.mkdir(exist_ok=True)
        p.write_bytes(png_bytes())
        return self.ledger.add_output("image", p, "upload", filename="r.png")["id"]

    def job(self, kind, **params):
        base = sdcpp.normalize(kind, {"prompt": "a cat", "width": 1000, "height": 700, "seed": 7, **params}, self.ledger)
        return Job(id="job123456789", tab="image", kind=kind, params=base)

    def test_normalize_snaps_to_64_and_fixes_steps(self):
        p = sdcpp.normalize("h3image.t2i", {"prompt": "x", "width": 1000, "height": 700, "steps": 3})
        self.assertEqual((p["width"], p["height"], p["steps"], p["seed"], p["references"]), (1024, 704, 16, None, []))
        with self.assertRaises(ValueError):
            sdcpp.normalize("h3image.t2i", {"prompt": "x", "references": ["a"]})
        with self.assertRaises(ValueError):
            sdcpp.normalize("h3image.edit", {"prompt": "x", "references": []})

    async def test_edit_flow_sends_references_as_data_urls(self):
        server = FakeServer(["queued", "generating", "completed"])
        job = self.job("h3image.edit", references=[self.ref()])
        await sdcpp.run(job, self.ctx(server))
        body = server.submitted[0]
        self.assertEqual((body["width"], body["height"], body["seed"]), (1024, 704, 7))
        self.assertEqual(len(body["ref_images"]), 1)
        self.assertTrue(body["ref_images"][0].startswith("data:image/png;base64,"))
        self.assertEqual(body["sample_params"]["sample_steps"], 16)
        self.assertEqual(body["sample_params"]["guidance"]["txt_cfg"], 1.0)
        (rec,) = self.ledger.list_outputs(tab="image")
        self.assertEqual((rec["path"], rec["width"], rec["height"]), ("image/job123456789.png", 64, 48))
        self.assertEqual(job.outputs, [rec["id"]])
        self.assertEqual(job.result["engine"], "sdcpp")

    async def test_t2i_random_seed(self):
        server = FakeServer(["completed"])
        job = self.job("h3image.t2i", seed=None)
        await sdcpp.run(job, self.ctx(server))
        self.assertEqual(server.submitted[0]["seed"], -1)
        self.assertEqual(server.submitted[0]["ref_images"], [])

    async def test_failed_and_cancelled(self):
        with self.assertRaises(JobFailed) as cm:
            await sdcpp.run(self.job("h3image.t2i"), self.ctx(FakeServer(["generating", "failed"], error="out of memory")))
        self.assertIn("out of memory", cm.exception.message)
        with self.assertRaises(JobCancelled):
            await sdcpp.run(self.job("h3image.t2i"), self.ctx(FakeServer(["generating", "cancelled"])))

    async def test_cancel_request_reaches_the_server(self):
        server = FakeServer(["generating", "generating", "cancelled"])
        job = self.job("h3image.t2i")

        def flip(_server):
            job.cancel_requested = True
            return "generating"
        server.statuses = ["generating", flip, "cancelled"]
        with mock.patch.object(FakeServer, "__call__", _call_with_callable(server)):
            with self.assertRaises(JobCancelled):
                await sdcpp.run(job, self.ctx(server))
        self.assertEqual(server.cancels, [1])


def _call_with_callable(server):
    orig = FakeServer.__call__

    def call(self, req):
        for i, st in enumerate(self.statuses):
            if callable(st) and req.url.path == "/sdcpp/v1/jobs/job_1" and self.polls == i:
                self.statuses[i] = st(self)
        return orig(self, req)
    return call


class SdcppCommandTest(unittest.TestCase):
    def test_command_needs_binary_and_models(self):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            with self.assertRaises(components.ComponentNotInstalled):
                components._sdcpp_command(d, 8643, 6)
            (d / "bin").mkdir()
            (d / "bin" / "sd-server").write_text("")
            with self.assertRaises(components.ComponentNotInstalled) as cm:
                components._sdcpp_command(d, 8643, 6)
            self.assertIn("diffusion_models", cm.exception.hint)
            for sub, name in (("diffusion_models", "flux.gguf"), ("text_encoders", "te.gguf"), ("vae", "vae.safetensors")):
                (d / "models" / sub).mkdir(parents=True)
                (d / "models" / sub / name).write_text("")
            cmd = components._sdcpp_command(d, 8643, 6)
            self.assertEqual(cmd[0], str(d / "bin" / "sd-server"))
            self.assertIn("--max-vram", cmd)
            self.assertEqual(cmd[cmd.index("--max-vram") + 1], "6")
            self.assertEqual(cmd[cmd.index("--diffusion-model") + 1], str(d / "models" / "diffusion_models" / "flux.gguf"))

    def test_max_vram(self):
        self.assertEqual(components.sdcpp_max_vram_gib(16376), 14)       # 16GB → 総量 − 1.5GiB
        self.assertEqual(components.sdcpp_max_vram_gib(6144), 4)         # 6GB → 下限 4
        self.assertEqual(components.sdcpp_max_vram_gib(98000, 8192), 8)  # share の利用枠が優先
        self.assertEqual(components.sdcpp_max_vram_gib(None), 6)       # 分からなければ 6


if __name__ == "__main__":
    unittest.main()
