# Copyright 2026 YUZUKI. Licensed under the Apache License, Version 2.0.
# SPDX-License-Identifier: Apache-2.0
"""顔照合の計算役(studio の外の Python で動かす: insightface + onnxruntime + OpenCV の入った venv。studio のパッケージは読み込まない)。

  <python> studio/facecheck_worker.py compare <参照画像> <動画1> [<動画2> ...] [--frames N]
    → 標準出力の最後の 1 行に JSON:
      {"reference": {"found": true/false, "faces": 参照画像で見つかった顔の数},
       "videos": [{"path": ..., "frames": 測ったコマ数, "found": 顔のあったコマ数, "sims": [各コマの cos 類似(顔が無いコマは null)],
                   "max": 最大, "mean": 平均(顔のあったコマ), "multi": 顔が 2 つ以上あったコマ数}, ...]}
    参照画像は一番大きい顔(det_score > 0.5)の埋め込み。動画は等間隔に N コマ(既定 6)を取り、各コマの一番大きい顔の埋め込みと cos 類似を出す。
    埋め込みは insightface の buffalo_l(ArcFace w600k_r50)。目安: 0.5 以上でかなり近い、0.2 以下は別人(story-studio の実測と同じ物差し)。
    CPU で動かす(GPU は H3 が使っている)。モデルは INSIGHTFACE_HOME(無ければ ~/.insightface)に初回だけ取得される(約 280MB)。
"""
from __future__ import annotations

import json
import sys


def _largest_face(app, image):
    faces = [f for f in app.get(image) if float(f.det_score) > 0.5]
    if not faces:
        return None
    return max(faces, key=lambda f: float((f.bbox[2] - f.bbox[0]) * (f.bbox[3] - f.bbox[1]))), len(faces)


def _cos(a, b) -> float:
    import numpy as np
    a, b = np.asarray(a, dtype="float32"), np.asarray(b, dtype="float32")
    return float(np.dot(a, b) / ((np.linalg.norm(a) * np.linalg.norm(b)) or 1.0))


def compare(reference: str, videos: list, n_frames: int = 6) -> dict:
    import cv2
    from insightface.app import FaceAnalysis

    app = FaceAnalysis(name="buffalo_l", providers=["CPUExecutionProvider"], allowed_modules=["detection", "recognition"])
    app.prepare(ctx_id=-1, det_size=(640, 640))
    ref_img = cv2.imread(reference)
    if ref_img is None:
        return {"error": f"参照画像を読めません: {reference}"}
    ref = _largest_face(app, ref_img)
    out = {"reference": {"found": ref is not None, "faces": ref[1] if ref else 0}, "videos": []}
    if ref is None:
        return out
    ref_emb = ref[0].normed_embedding
    for path in videos:
        cap = cv2.VideoCapture(path)
        total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        sims, multi, found = [], 0, 0
        if total > 0:
            # 区間を等分した真ん中のコマ(preview_scenes と同じ取り方)
            for i in range(n_frames):
                cap.set(cv2.CAP_PROP_POS_FRAMES, int(total * (i + 0.5) / n_frames))
                ok, frame = cap.read()
                if not ok:
                    sims.append(None)
                    continue
                face = _largest_face(app, frame)
                if face is None:
                    sims.append(None)
                    continue
                found += 1
                multi += face[1] > 1
                sims.append(round(_cos(ref_emb, face[0].normed_embedding), 3))
        cap.release()
        valid = [s for s in sims if s is not None]
        out["videos"].append({"path": path, "frames": len(sims), "found": found, "sims": sims,
                              "max": max(valid) if valid else None,
                              "mean": round(sum(valid) / len(valid), 3) if valid else None, "multi": multi})
    return out


def main(argv: list) -> int:
    if len(argv) < 3 or argv[0] != "compare":
        print(json.dumps({"error": "usage: compare <reference_image> <video>... [--frames N]"}))
        return 2
    n_frames = 6
    if "--frames" in argv:
        i = argv.index("--frames")
        n_frames = int(argv[i + 1])
        argv = argv[:i] + argv[i + 2:]
    print(json.dumps(compare(argv[1], argv[2:], n_frames), ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
