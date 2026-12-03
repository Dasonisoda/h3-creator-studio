# Copyright 2026 YUZUKI. Licensed under the Apache License, Version 2.0.
# SPDX-License-Identifier: Apache-2.0
"""ACE-Step 1.5 を acestep.cpp(ace-server)で動かす音楽のハンドラ(ライト版、docs/LITE.md)。

仕事の種類と params、曲のプラン作り(prepare: 管理役の LLM)は handlers/ace.py と同じ。違いはエンジンの API だけ:
  thinking あり: POST /lm(ACE の LM が BPM・調・歌詞・音響トークンを決める)→ 結果ごとに POST /synth(DiT + VAE)→ mp3
  thinking なし: POST /synth に直接(DiT だけ。キャプションと歌詞をそのまま使う)
  おまかせ(ace.omakase): 一言をキャプションにして /lm に渡す(LM が曲の中身を決める。歌詞も LM が書く)
仕事は GET /job?id=N で見て、done なら GET /job?id=N&result=1 で取る(/synth の結果は multipart/mixed: 音声 + 潜在表現)。
中止は POST /job?id=N&cancel=1。モデル名は GGUF のファイル名(.gguf まで)。
"""
import asyncio
import json
import logging
import time

import httpx

from .. import media
from ..jobs import Ctx, Handler, Job, JobCancelled, JobFailed
from . import ace
from .common import error_text as _error_text

log = logging.getLogger("studio.acecpp")

COMPONENT = "acecpp"
POLL_S = 1.0
TOTAL_TIMEOUT_S = 30 * 60
MAX_POLL_ERRORS = 30
SOLVERS = {"ODE": "euler", "SDE": "sde"}


def normalize(kind: str, params: dict, ledger=None) -> dict:
    return ace.normalize(kind, params, ledger)        # 項目は同じ(model は GGUF の名前)


def _client(ctx: Ctx, timeout: float = 60.0) -> httpx.AsyncClient:
    spec = ctx.sched.comps[COMPONENT].spec
    return httpx.AsyncClient(base_url=spec.base_url, timeout=timeout, transport=ctx.transport)


async def list_models(base_url: str, transport=None) -> dict:
    """ace-server の /props から DiT の GGUF の一覧(画面の形は handlers/ace.list_models と同じ)。"""
    try:
        async with httpx.AsyncClient(base_url=base_url, timeout=5.0, transport=transport) as c:
            r = await c.get("/props")
            r.raise_for_status()
            names = list((r.json().get("models") or {}).get("dit") or [])
    except (httpx.HTTPError, ValueError):
        return {"models": [], "default_model": None, "note": "ACE(acestep.cpp)が起動していません"}
    default = next((n for n in names if "turbo" in n.lower()), names[0] if names else None)
    return {"models": [{"name": n, "is_loaded": True, "vram_ok": True, "min_vram_gb": None, "is_default": n == default} for n in names],
            "default_model": default}


def build_requests(p: dict, plan: dict, seed: int) -> tuple:
    """(LM に渡す本文 or None, DiT に渡す本文)。thinking なら LM の結果を DiT の本文の代わりに使う。"""
    inst, omakase = p["instrumental"], "query" in p
    lyrics = ace.INSTRUMENTAL_LYRICS if inst else ("" if omakase else plan["lyrics"])
    caption = (p["query"] + (" (instrumental, no vocals)" if inst and "instrumental" not in p["query"].lower() else "")) if omakase else plan["caption"]
    body = {"caption": caption, "lyrics": lyrics, "duration": 0 if p["duration"] == -1 else p["duration"],
            "vocal_language": "" if inst else ace.LANGUAGES[p["language"]], "seed": seed,
            "lm_negative_prompt": p["negative_prompt"], "use_cot_caption": True, "output_format": "mp3",
            "synth_batch_size": 1, "lm_batch_size": p["batch_size"]}
    if p["model"]:
        body["synth_model"] = p["model"]
    if p["steps"]:
        body["inference_steps"] = p["steps"]
    if p["shift"] is not None:
        body["shift"] = p["shift"]
    if p["infer_method"]:
        body["solver"] = SOLVERS[p["infer_method"]]
    if not p["thinking"] and not omakase:
        return None, {**body, "synth_batch_size": p["batch_size"]}      # DiT だけ: 曲数は synth 側で
    return body, None


async def _submit(c: httpx.AsyncClient, path: str, body: dict) -> str:
    r = await c.post(path, json=body)
    if r.status_code != 200:
        raise JobFailed(f"ACE(acestep.cpp)が仕事を受け付けませんでした: {_error_text(r)}")
    try:
        return str(r.json()["id"])
    except (ValueError, KeyError):
        raise JobFailed("ACE(acestep.cpp)の返事が読めません")


async def _wait(job: Job, c: httpx.AsyncClient, remote: str, label: str) -> None:
    t0, errors, cancel_sent = time.monotonic(), 0, False
    while True:
        if job.cancel_requested and not cancel_sent:
            cancel_sent = await _send_cancel(c, remote)
        try:
            r = await c.get(f"/job?id={remote}", timeout=15.0)
            r.raise_for_status()
            status, errors = str(r.json().get("status")), 0
        except (httpx.HTTPError, ValueError) as e:
            errors += 1
            if errors > MAX_POLL_ERRORS:
                raise JobFailed(f"ACE(acestep.cpp)と通信できません: {e}")
            await asyncio.sleep(POLL_S)
            continue
        if status == "done":
            return
        if status == "cancelled":
            raise JobCancelled()
        if status == "failed":
            raise JobFailed(f"ACE(acestep.cpp)が失敗を報告しました({label})")
        job.message = label
        if time.monotonic() - t0 > TOTAL_TIMEOUT_S:
            await _send_cancel(c, remote)
            raise JobFailed("生成が 30 分以内に終わりませんでした")
        await asyncio.sleep(POLL_S)


def first_part(data: bytes, content_type: str) -> bytes:
    """multipart/mixed(曲ごとに音声と潜在表現)の最初の部分(音声)。multipart でなければそのまま。"""
    if "multipart" not in (content_type or ""):
        return data
    boundary = content_type.split("boundary=", 1)[1].split(";")[0].strip().strip('"').encode()
    for chunk in data.split(b"--" + boundary):
        chunk = chunk.strip(b"\r\n")
        if not chunk or chunk.startswith(b"--"):
            continue
        sep = chunk.find(b"\r\n\r\n")
        if sep >= 0:
            return chunk[sep + 4:]
    raise JobFailed("ACE(acestep.cpp)の結果に音声がありません")


async def run(job: Job, ctx: Ctx) -> None:
    p, plan = job.params, job.result["plan"]
    omakase = job.kind == "ace.omakase"
    t0 = time.monotonic()
    seed = p["seed"] if p["seed"] is not None else int(time.time() * 1000) % (2**31 - 1)
    lm_body, synth_body = build_requests(p, plan, seed)
    async with _client(ctx, timeout=120.0) as c:
        if lm_body is not None:
            job.message = "ACE の LM が曲の構成を考えています"
            lm_id = await _submit(c, "/lm", lm_body)
            job.remote_id = lm_id
            await _wait(job, c, lm_id, "ACE の LM が曲の構成を考えています")
            r = await c.get(f"/job?id={lm_id}&result=1", timeout=60.0)
            try:
                enriched = r.json()
            except ValueError:
                raise JobFailed("ACE(acestep.cpp)の LM の結果が読めません")
            if not isinstance(enriched, list) or not enriched:
                raise JobFailed("ACE(acestep.cpp)の LM が結果を返しませんでした")
            synth_bodies = [{**e, "synth_batch_size": 1, "output_format": "mp3"} for e in enriched]
        else:
            synth_bodies = [synth_body]
        results = []
        for i, body in enumerate(synth_bodies, 1):
            if job.cancel_requested:
                raise JobCancelled()
            sid = await _submit(c, "/synth", body)
            job.remote_id = sid
            await _wait(job, c, sid, f"ACE-Step で生成しています({i}/{len(synth_bodies)})")
            r = await c.get(f"/job?id={sid}&result=1", timeout=120.0)
            if r.status_code != 200:
                raise JobFailed(f"ACE(acestep.cpp)の結果を取れませんでした: {_error_text(r)}")
            results.append((body, first_part(r.content, r.headers.get("content-type", ""))))
        job.message = "音楽を取り込んでいます"
        first = results[0][0]
        if omakase:     # LM が決めた中身を、画面と台帳に残す
            plan.update(caption=first.get("caption") or plan["caption"], lyrics=first.get("lyrics") or "")
        info = {"bpm": first.get("bpm"), "key_scale": first.get("keyscale"), "time_signature": first.get("timesignature")}
        model = p["model"] or first.get("synth_model")
        job.result.update(generation_seconds=round(time.monotonic() - t0, 1), seed=seed, model=model, engine="acecpp", **info)
        n = 0
        for body, audio in results:
            for k in range(max(1, int(body.get("synth_batch_size") or 1))):
                n += 1
                suffix = f"_{n}" if len(results) > 1 or int(body.get("synth_batch_size") or 1) > 1 else ""
                dest = ctx.outputs_dir / "audio" / f"{job.id}{suffix}.mp3"
                dest.parent.mkdir(parents=True, exist_ok=True)
                if k == 0:
                    await asyncio.to_thread(dest.write_bytes, audio)
                else:
                    break          # 複数曲は multipart の 2 つ目以降(未対応: 1 曲目だけ取り込む)
                seconds = (await asyncio.to_thread(media.probe, dest))["duration_s"] or body.get("duration")
                rec = await asyncio.to_thread(ctx.ledger.add_output, "audio", dest, job.tab, job.id, dest.name,
                                              {**p, "theme": plan["theme"], "lyrics": body.get("lyrics") or plan["lyrics"],
                                               "caption": body.get("caption") or plan["caption"], **info, "seed": seed, "model": model,
                                               "kind": job.kind, "result": {k2: v for k2, v in job.result.items() if k2 != "plan"}},
                                              duration_s=seconds)
                job.outputs.append(rec["id"])


async def _send_cancel(c: httpx.AsyncClient, remote: str) -> bool:
    try:
        r = await c.post(f"/job?id={remote}&cancel=1", timeout=15.0)
        return r.status_code < 300
    except httpx.HTTPError:
        return False


async def cancel(job: Job, ctx: Ctx) -> None:
    if not job.remote_id:
        return
    async with _client(ctx, timeout=15.0) as c:
        await _send_cancel(c, job.remote_id)


HANDLER = Handler(component=COMPONENT, normalize=normalize, run=run, cancel=cancel, prepare=ace.prepare)
HANDLERS = {"ace.simple": HANDLER, "ace.omakase": HANDLER}
