# Copyright 2026 YUZUKI. Licensed under the Apache License, Version 2.0.
# SPDX-License-Identifier: Apache-2.0
"""顔照合: MV・ショート動画の参照人物画像と、各シーンの動画のコマの顔を、決定論の顔埋め込み(insightface buffalo_l、ArcFace)で比べる。

なぜ: エージェント(LLM)の目で「同じ人物か」を判定させると当てにならない(2026-12-02 の検証で、花の参照画像と女性のコマを「一致」と
言った。docs の llm-validation)。構図や場面の読み取りは LLM に、人物の同一性は数値に任せる。story-studio の facecheck と同じ物差し。

計算は studio の外の Python(studio/facecheck_worker.py を [facecheck] python で動かす。insightface + onnxruntime + OpenCV の入った venv。
既定は <tools_dir>/.venv = components/facecheck/.venv。`setup --only facecheck` で入れる)。無ければ available() が False で、API は 503 を返す。
CPU で動かす(GPU は H3 が使っている)。1 シーン 6 コマで、モデルの読み込み 4 秒 + 1 コマ 0.3 秒ほど。

判定の目安(cos 類似。insightface の経験則): SAME 以上(0.45)で同じ人物、DIFFERENT 以下(0.25)で別人、間は不明。コマごとの最大値で見る
(動画は横顔・小さい顔が混ざるので平均は低めに出る)。実測(2026-12-02、H3 の MV のコマ): 同じ人物 0.60〜0.91、別人 −0.05〜0.16。
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import subprocess
import sys
from pathlib import Path
from typing import Optional

from . import config
from .mv_audio import venv_python

log = logging.getLogger("studio.facecheck")

WORKER = Path(__file__).resolve().parent / "facecheck_worker.py"
FRAMES = 6                     # 1 シーンから取るコマの数
SAME, DIFFERENT = 0.45, 0.25   # cos 類似のしきい値(同じ人物 / 別人)。間は "uncertain"
TIMEOUT_S = 600
PACKAGES = ["insightface==0.7.3", "onnxruntime", "opencv-python-headless", "numpy<2.3"]      # setup --only facecheck が入れるもの
MODEL_SIZE_HINT = "約 280MB"   # buffalo_l(初回に INSIGHTFACE_HOME へ取得)


def _cfg(settings=None) -> dict:
    s = settings or config.settings
    return {**config.FACECHECK_DEFAULTS, **getattr(s, "facecheck", {})}


def tools_dir(settings=None) -> Path:
    p = Path(str(_cfg(settings).get("tools_dir") or config.FACECHECK_DEFAULTS["tools_dir"])).expanduser()
    return p if p.is_absolute() else (settings or config.settings).root / p


def python_path(settings=None, plat: str = None) -> Path:
    """計算役の Python: [facecheck] python(絶対パス)→ <tools_dir>/.venv の python。"""
    override = str(_cfg(settings).get("python") or "").strip()
    if override:
        return Path(override).expanduser()
    return venv_python(tools_dir(settings) / ".venv", plat)


def available(settings=None) -> bool:
    return python_path(settings).is_file()


def status(settings=None) -> dict:
    return {"available": available(settings), "python": str(python_path(settings)), "same": SAME, "different": DIFFERENT}


def verdict(sim_max: Optional[float], ref_found: bool, found: int) -> str:
    """1 シーンの判定: no_reference_face(参照に顔が無い)/ no_face(コマに顔が無い)/ same / different / uncertain。"""
    if not ref_found:
        return "no_reference_face"
    if not found or sim_max is None:
        return "no_face"
    if sim_max >= SAME:
        return "same"
    if sim_max <= DIFFERENT:
        return "different"
    return "uncertain"


def run_worker(reference: Path, videos: list, frames: int = FRAMES, settings=None, timeout_s: float = TIMEOUT_S) -> dict:
    """計算役を 1 回動かして、参照画像と動画の列を比べる(JSON)。使えない・失敗なら RuntimeError。"""
    py = python_path(settings)
    if not py.is_file():
        raise RuntimeError("顔照合の道具が入っていません(setup --only facecheck で入れるか、[facecheck] python を設定してください)")
    env = {**os.environ, "INSIGHTFACE_HOME": str(tools_dir(settings) / "models"), "OMP_NUM_THREADS": str(max(2, (os.cpu_count() or 4) // 2))}
    argv = [str(py), str(WORKER), "compare", str(reference), *[str(v) for v in videos], "--frames", str(int(frames))]
    try:
        proc = subprocess.run(argv, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout_s, env=env)
    except subprocess.TimeoutExpired:
        raise RuntimeError(f"顔照合が {timeout_s:.0f} 秒以内に終わりませんでした")
    except OSError as e:
        raise RuntimeError(f"顔照合を起動できません: {e}")
    lines = [ln for ln in proc.stdout.strip().splitlines() if ln.strip()]
    if proc.returncode != 0 or not lines:
        raise RuntimeError("顔照合の計算に失敗しました: " + (proc.stderr.strip().splitlines() or ["(出力なし)"])[-1][:300])
    try:
        out = json.loads(lines[-1])
    except ValueError:
        raise RuntimeError("顔照合の出力を読めません: " + lines[-1][:200])
    if out.get("error"):
        raise RuntimeError("顔照合: " + str(out["error"]))
    return out


def check_scenes(reference: Path, clips: list, frames: int = FRAMES, settings=None) -> dict:
    """clips = [(シーン番号, 動画のパス)]。{"reference": {...}, "scenes": [{index, frames, found, multi, sim_max, sim_mean, sims, verdict}]}"""
    out = run_worker(reference, [p for _, p in clips], frames, settings)
    ref_found = bool(out.get("reference", {}).get("found"))
    scenes = []
    for (index, _), v in zip(clips, out.get("videos", [])):
        scenes.append({"index": index, "frames": v.get("frames", 0), "found": v.get("found", 0), "multi": v.get("multi", 0),
                       "sim_max": v.get("max"), "sim_mean": v.get("mean"), "sims": v.get("sims", []),
                       "verdict": verdict(v.get("max"), ref_found, v.get("found", 0))})
    return {"reference": out.get("reference", {"found": False, "faces": 0}), "thresholds": {"same": SAME, "different": DIFFERENT},
            "scenes": scenes}


def check_image(reference: Path, settings=None) -> dict:
    """参照人物画像に顔があるか(制作を始める前の門番)。{"found": bool, "faces": 数}。道具が無い・失敗なら RuntimeError。"""
    out = run_worker(reference, [], 1, settings, timeout_s=120)
    ref = out.get("reference") or {}
    return {"found": bool(ref.get("found")), "faces": int(ref.get("faces") or 0)}


async def check_image_async(reference: Path, settings=None) -> dict:
    return await asyncio.to_thread(check_image, reference, settings)


async def check_scenes_async(reference: Path, clips: list, frames: int = FRAMES, settings=None) -> dict:
    return await asyncio.to_thread(check_scenes, reference, clips, frames, settings)


def install_steps(settings=None, plat: str = None) -> list:
    """setup --only facecheck が実行するコマンド(uv venv + pip)。[(説明, argv)]。"""
    venv = tools_dir(settings) / ".venv"
    py = venv_python(venv, plat)
    steps = []
    if not py.is_file():
        steps.append(("facecheck: 仮想環境の作成(uv venv)", ["uv", "venv", "--python", "3.12", str(venv)]))
    steps.append(("facecheck: insightface / onnxruntime / OpenCV の導入", ["uv", "pip", "install", "--python", str(py), *PACKAGES]))
    return steps


def ready(py: Path, run=subprocess.run) -> bool:
    """その Python が insightface・onnxruntime・cv2 を読み込めるか。"""
    if not Path(py).is_file():
        return False
    try:
        r = run([str(py), "-c", "import insightface, onnxruntime, cv2, numpy"], capture_output=True, timeout=300)
    except (OSError, subprocess.SubprocessError):
        return False
    return r.returncode == 0
