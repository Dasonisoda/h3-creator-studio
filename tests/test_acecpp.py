# Copyright 2026 YUZUKI. Licensed under the Apache License, Version 2.0.
# SPDX-License-Identifier: Apache-2.0
import json
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

import httpx

from studio.handlers import acecpp
from studio.jobs import Ctx, Job, JobCancelled, JobFailed
from studio.ledger import Ledger

MP3 = b"ID3\x03\x00\x00\x00\x00\x00\x00" + b"\x00" * 64


def multipart(parts: list) -> tuple:
    boundary = b"ace-batch-boundary"
    body = b""
    for ct, data in parts:
        body += b"--" + boundary + b"\r\nContent-Type: " + ct + b"\r\n\r\n" + data + b"\r\n"
    body += b"--" + boundary + b"--\r\n"
    return body, "multipart/mixed; boundary=ace-batch-boundary"


class FakeAceServer:
    """ace-server の代わり: /lm と /synth は仕事を作り、/job で状態と結果を返す。"""

    def __init__(self, lm_polls=("running", "done"), synth_polls=("running", "done"), fail_synth=False):
        self.lm_polls, self.synth_polls, self.fail_synth = list(lm_polls), list(synth_polls), fail_synth
        self.lm_bodies, self.synth_bodies, self.cancels = [], [], []
        self.jobs = {}           # id -> {"kind", "polls"}

    def __call__(self, req: httpx.Request) -> httpx.Response:
        path, q = req.url.path, dict(req.url.params)
        if req.method == "GET" and path == "/props":
            return httpx.Response(200, json={"version": "x", "models": {"dit": ["acestep-v15-turbo-Q4_K_M.gguf", "acestep-v15-base-Q8_0.gguf"]}})
        if req.method == "POST" and path in ("/lm", "/synth"):
            body = json.loads(req.content)
            (self.lm_bodies if path == "/lm" else self.synth_bodies).append(body)
            jid = str(len(self.jobs) + 1)
            self.jobs[jid] = {"kind": path, "polls": 0, "body": body}
            return httpx.Response(200, json={"id": jid})
        if req.method == "POST" and path == "/job" and q.get("cancel") == "1":
            self.cancels.append(q["id"])
            return httpx.Response(200, json={"status": "cancelled"})
        if req.method == "GET" and path == "/job":
            job = self.jobs[q["id"]]
            if q.get("result") == "1":
                if job["kind"] == "/lm":
                    out = [{**job["body"], "bpm": 120, "keyscale": "C major", "timesignature": "4", "audio_codes": "1,2,3",
                            "lyrics": job["body"]["lyrics"] or "[Verse]\nla la", "caption": job["body"]["caption"] + " (expanded)"}
                           for _ in range(int(job["body"].get("lm_batch_size") or 1))]
                    return httpx.Response(200, json=out)
                data, ct = multipart([(b"audio/mpeg", MP3), (b"application/octet-stream", b"latent")])
                return httpx.Response(200, content=data, headers={"content-type": ct})
            job["polls"] += 1
            seq = self.lm_polls if job["kind"] == "/lm" else self.synth_polls
            st = seq[min(job["polls"] - 1, len(seq) - 1)]
            if st == "done" and job["kind"] == "/synth" and self.fail_synth:
                st = "failed"
            return httpx.Response(200, json={"status": st})
        return httpx.Response(404, json={"error": path})


class AcecppTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.ledger = Ledger(self.root)
        self.addCleanup(self.ledger.close)
        for target, attr in ((acecpp, "POLL_S"),):
            p = mock.patch.object(target, attr, 0.01)
            p.start()
            self.addCleanup(p.stop)
        probe = mock.patch("studio.media.probe", lambda path: {"duration_s": 12.3})
        probe.start()
        self.addCleanup(probe.stop)
        self.sched = types.SimpleNamespace(comps={"acecpp": types.SimpleNamespace(spec=types.SimpleNamespace(base_url="http://acecpp.test"))})

    def ctx(self, server):
        return Ctx(self.sched, self.ledger, self.root, transport=httpx.MockTransport(server))

    def job(self, kind="ace.simple", **params):
        base = {"genre": "J-POP", "theme": "朝", "lyrics": "[Verse]\n朝の光", "caption": "bright j-pop", "language": "Japanese",
                "duration": 30, "seed": 5, "thinking": True, "batch_size": 1}
        p = acecpp.normalize(kind, {**base, **params})
        job = Job(id="job123456789", tab="music", kind=kind, params=p)
        job.result["plan"] = {"theme": p.get("theme", ""), "lyrics": p.get("lyrics", ""), "caption": p.get("caption", "") or "x"}
        return job

    async def test_thinking_flow_lm_then_synth(self):
        server = FakeAceServer()
        job = self.job()
        await acecpp.run(job, self.ctx(server))
        lm = server.lm_bodies[0]
        self.assertEqual((lm["caption"], lm["lyrics"], lm["duration"], lm["vocal_language"], lm["seed"], lm["lm_batch_size"]),
                         ("bright j-pop", "[Verse]\n朝の光", 30, "ja", 5, 1))
        self.assertEqual(server.synth_bodies[0]["audio_codes"], "1,2,3")     # LM の結果をそのまま DiT へ
        self.assertEqual(server.synth_bodies[0]["synth_batch_size"], 1)
        (rec,) = self.ledger.list_outputs(tab="music")
        self.assertEqual((rec["path"], rec["duration_s"]), ("audio/job123456789.mp3", 12.3))
        self.assertEqual((self.root / "audio" / "job123456789.mp3").read_bytes(), MP3)     # multipart の 1 つ目(音声)だけ
        self.assertEqual((job.result["bpm"], job.result["key_scale"], job.result["engine"]), (120, "C major", "acecpp"))
        self.assertEqual(job.outputs, [rec["id"]])

    async def test_no_thinking_goes_straight_to_synth(self):
        server = FakeAceServer()
        job = self.job(thinking=False, steps=8, infer_method="SDE", model="acestep-v15-turbo-Q4_K_M.gguf")
        await acecpp.run(job, self.ctx(server))
        self.assertEqual(server.lm_bodies, [])
        body = server.synth_bodies[0]
        self.assertEqual((body["inference_steps"], body["solver"], body["synth_model"]), (8, "sde", "acestep-v15-turbo-Q4_K_M.gguf"))

    async def test_omakase_uses_the_query_as_caption(self):
        server = FakeAceServer()
        job = self.job("ace.omakase", query="さわやかな夏の歌", instrumental=True)
        await acecpp.run(job, self.ctx(server))
        lm = server.lm_bodies[0]
        self.assertIn("さわやかな夏の歌", lm["caption"])
        self.assertIn("instrumental", lm["caption"])
        self.assertEqual(lm["lyrics"], "[Instrumental]")
        self.assertEqual(job.result["plan"]["caption"], lm["caption"] + " (expanded)")   # LM が決めた中身を残す

    async def test_failed_and_cancelled(self):
        with self.assertRaises(JobFailed):
            await acecpp.run(self.job(), self.ctx(FakeAceServer(fail_synth=True)))
        server = FakeAceServer(lm_polls=("running", "cancelled"))
        with self.assertRaises(JobCancelled):
            await acecpp.run(self.job(), self.ctx(server))

    async def test_list_models_from_props(self):
        models = await acecpp.list_models("http://acecpp.test", httpx.MockTransport(FakeAceServer()))
        self.assertEqual(models["default_model"], "acestep-v15-turbo-Q4_K_M.gguf")
        self.assertEqual([m["name"] for m in models["models"]], ["acestep-v15-turbo-Q4_K_M.gguf", "acestep-v15-base-Q8_0.gguf"])

    def test_first_part(self):
        data, ct = multipart([(b"audio/mpeg", b"AUDIO"), (b"application/octet-stream", b"LATENT")])
        self.assertEqual(acecpp.first_part(data, ct), b"AUDIO")
        self.assertEqual(acecpp.first_part(b"raw", "audio/mpeg"), b"raw")


if __name__ == "__main__":
    unittest.main()
