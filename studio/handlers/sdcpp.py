# Copyright 2026 YUZUKI. Licensed under the Apache License, Version 2.0.
# SPDX-License-Identifier: Apache-2.0
"""FLUX 3 Klein(stable-diffusion.cpp の sd-server)の画像のハンドラ(ライト版、docs/LITE.md)。

仕事の種類は H3-Image と同じ(`h3image.t2i` / `h3image.edit`)で、版が lite のときだけこちらに送られる(handlers/__init__.py)。
流れ: 参照画像を base64 で添えて `/sdcpp/v1/img_gen` に投げる → `/sdcpp/v1/jobs/<id>` を 1 秒おきに見る → 結果の base64 を PNG に書いて
取り込む。FLUX 3 Klein は蒸留版なので step 16・CFG 1.0・flow shift 16(flux3-klein-studio と同じ)。
"""
import asyncio
import base64
import logging
import time
from pathlib import Path

import httpx

from ..jobs import Ctx, Handler, Job, JobCancelled, JobFailed
from ..styles import apply_style, check_style
from .common import error_text as _error_text

log = logging.getLogger("studio.sdcpp")

COMPONENT = "sdcpp"
POLL_S = 1.0
TOTAL_TIMEOUT_S = 30 * 60
MAX_POLL_ERRORS = 30
MAX_REFS = 10                   # sd.cpp の FLUX 3 は参照画像 10 枚まで
MIN_SIZE, MAX_SIZE, SNAP = 256, 2048, 64     # FLUX 3 は 64 の倍数。6〜8GB の GPU では 2048 までにする
STEPS, FLOW_SHIFT, CFG = 16, 16.0, 1.0


def _snap(value, name: str) -> int:
    try:
        v = int(value)
    except (TypeError, ValueError, OverflowError):
        raise ValueError(f"{name} は整数で指定してください")
    return min(MAX_SIZE, max(MIN_SIZE, round(v / SNAP) * SNAP))


def normalize(kind: str, params: dict, ledger=None) -> dict:
    """画面から来た params を検証して整える(H3-Image と同じ項目。steps は受けるが FLUX の既定 16 に固定)。"""
    mode = kind.split(".", 1)[1]
    prompt = str(params.get("prompt") or "").strip()
    if not 1 <= len(prompt) <= 8000:
        raise ValueError("プロンプトは 1〜8000 文字で入力してください")
    refs = [str(r) for r in (params.get("references") or [])]
    if mode == "t2i" and refs:
        raise ValueError("t2i では参照画像を使えません(edit を使ってください)")
    if mode == "edit" and not 1 <= len(refs) <= MAX_REFS:
        raise ValueError(f"参照画像は 1〜{MAX_REFS} 枚にしてください")
    seed = params.get("seed")
    if seed in (None, ""):
        seed = None
    else:
        try:
            seed = int(seed)
        except (TypeError, ValueError, OverflowError):
            raise ValueError("seed は整数で指定してください")
    if ledger is not None:
        for r in refs:
            rec = ledger.get_output(r)
            if rec is None or rec["kind"] != "image":
                raise ValueError(f"参照画像が見つかりません: {r}")
    return {"prompt": prompt, "width": _snap(params.get("width", 1024), "width"),
            "height": _snap(params.get("height", 1024), "height"), "seed": seed, "steps": STEPS, "references": refs,
            "style": check_style(params.get("style")), "angle": "none"}


def _client(ctx: Ctx, timeout: float = 60.0) -> httpx.AsyncClient:
    spec = ctx.sched.comps[COMPONENT].spec
    return httpx.AsyncClient(base_url=spec.base_url, timeout=timeout, transport=ctx.transport)


def _data_url(path: Path, filename: str) -> str:
    ext = Path(filename).suffix.lower().lstrip(".") or "png"
    mime = {"jpg": "image/jpeg", "jpeg": "image/jpeg", "webp": "image/webp"}.get(ext, "image/png")
    return f"data:{mime};base64," + base64.b64encode(path.read_bytes()).decode("ascii")


def build_request(p: dict, refs: list) -> dict:
    """sd-server の img_gen の本文。参照画像があれば編集(FLUX 3 Klein は参照を見て描く)。"""
    body = {"prompt": apply_style(p["prompt"], p.get("style"), bool(refs)), "width": p["width"], "height": p["height"],
            "seed": -1 if p.get("seed") is None else int(p["seed"]), "batch_count": 1, "ref_images": refs,
            "sample_params": {"sample_method": "euler", "sample_steps": int(p.get("steps") or STEPS), "flow_shift": FLOW_SHIFT,
                              "guidance": {"txt_cfg": CFG}},
            "preview": "none", "output_format": "png"}
    return body


async def run(job: Job, ctx: Ctx) -> None:
    p = job.params
    refs = []
    for i, oid in enumerate(p["references"], 1):
        rec = ctx.ledger.get_output(oid)
        if rec is None:
            raise JobFailed(f"参照画像が見つかりません(削除されたかもしれません): {oid}")
        job.message = f"参照画像 {i}/{len(p['references'])} を読んでいます"
        refs.append(await asyncio.to_thread(_data_url, ctx.ledger.abs_path(rec["path"]), rec["filename"] or Path(rec["path"]).name))
    if job.cancel_requested:
        raise JobCancelled()
    async with _client(ctx, timeout=120.0) as c:
        r = await c.post("/sdcpp/v1/img_gen", json=build_request(p, refs))
        if r.status_code != 202:
            raise JobFailed(f"FLUX 3(sd-server)がジョブを受け付けませんでした: {_error_text(r)}")
        job.remote_id = r.json()["id"]
        t0 = time.monotonic()
        info = await _poll(job, c)
        images = ((info.get("result") or {}).get("images")) or []
        if not images or not images[0].get("b64_json"):
            raise JobFailed("FLUX 3(sd-server)が画像を返しませんでした")
        dest = ctx.outputs_dir / "image" / f"{job.id}.png"
        job.message = "画像を取り込んでいます"
        await asyncio.to_thread(_write_png, dest, images[0]["b64_json"])
        job.result = {"generation_seconds": round(time.monotonic() - t0, 2), "steps_used": p.get("steps") or STEPS, "engine": "sdcpp"}
        rec = await asyncio.to_thread(ctx.ledger.add_output, "image", dest, job.tab, job.id, dest.name,
                                      {**p, "kind": job.kind, "result": job.result})
        job.outputs.append(rec["id"])


def _write_png(dest: Path, b64: str) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(base64.b64decode(b64))


async def _poll(job: Job, c: httpx.AsyncClient) -> dict:
    t0, errors, cancel_sent = time.monotonic(), 0, False
    while True:
        if job.cancel_requested and not cancel_sent:
            cancel_sent = await _send_cancel(job, c)
        try:
            r = await c.get(f"/sdcpp/v1/jobs/{job.remote_id}", timeout=15.0)
            r.raise_for_status()
            info, errors = r.json(), 0
        except (httpx.HTTPError, ValueError) as e:
            errors += 1
            if errors > MAX_POLL_ERRORS:
                raise JobFailed(f"FLUX 3(sd-server)と通信できません: {e}")
            await asyncio.sleep(POLL_S)
            continue
        status = info.get("status")
        if status == "completed":
            return info
        if status == "failed":
            err = info.get("error") or {}
            raise JobFailed("FLUX 3(sd-server)が失敗を報告しました: " + str(err.get("message") if isinstance(err, dict) else err))
        if status == "cancelled":
            raise JobCancelled()
        if status == "generating":
            prog = info.get("progress")
            if isinstance(prog, (int, float)):
                job.progress = max(0.0, min(0.99, float(prog)))
            job.message = f"生成中 {round(job.progress * 100)}%" if job.progress else "生成中"
        else:
            job.message = "FLUX 3 の順番を待っています"
        if time.monotonic() - t0 > TOTAL_TIMEOUT_S:
            raise JobFailed("生成が 30 分以内に終わりませんでした")
        await asyncio.sleep(POLL_S)


async def _send_cancel(job: Job, c: httpx.AsyncClient) -> bool:
    if not job.remote_id:
        return False
    try:
        r = await c.post(f"/sdcpp/v1/jobs/{job.remote_id}/cancel", timeout=15.0)
        return r.status_code < 300
    except httpx.HTTPError:
        return False


async def cancel(job: Job, ctx: Ctx) -> None:
    if not job.remote_id:
        return
    async with _client(ctx, timeout=15.0) as c:
        await _send_cancel(job, c)


HANDLER = Handler(component=COMPONENT, normalize=normalize, run=run, cancel=cancel)
HANDLERS = {"h3image.t2i": HANDLER, "h3image.edit": HANDLER}
