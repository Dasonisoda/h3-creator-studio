# Copyright 2026 YUZUKI. Licensed under the Apache License, Version 2.0.
# SPDX-License-Identifier: Apache-2.0
"""SeedVR2 の CLI(numz/ComfyUI-SeedVR2_VideoUpscaler の inference_cli.py、Apache-2.0)を、VAE の分割上限を差し替えて動かす。

管理役(studio/upscale.py の run_seedvr2)が、components/upscale/seedvr2/.venv の Python で、作業フォルダを SeedVR2 の本体(repo)にして
子プロセスとして動かす。管理役の venv には torch も SeedVR2 も入れないので、ここは studio を import しない(その venv だけで動く)。

VAE は、1 つの層の仕事が configs_3b/main.yaml の vae.memory_limit(conv_max_mem / norm_max_mem、GiB。既定 0.5)を超えると畳み込みを分けて
回す。上限を 2.0 に上げると 48GB の GPU で 18% 速くなった(山 24GB → 33GB)が、24GB では OOM か遅くなった。CLI の引数には無いので、
本体を書き換えずに、set_memory_limit を差し替えてから CLI を走らせる(--vae-mem が 0.5 なら何も差し替えない)。
差し替えるのは、set_memory_limit が conv_max_mem を受けるクラス(VideoAutoencoderKL と VideoAutoencoderKLWrapper)だけ。

  python upscale_seedvr2.py --vae-mem 0.5 -- <inference_cli.py の引数...>
終了コードは CLI のもの(CLI は失敗すると sys.exit(1) する)。本体が見つからなければ、標準エラーに理由を 1 行出して終了コード 1。
"""
import argparse
import inspect
import os
import runpy
import sys
from pathlib import Path

DEFAULT_VAE_MEM = 0.5          # configs_3b/main.yaml の既定。これなら差し替えない
VAE_MODULES = ("src.models.video_vae_v3.modules.video_vae", "src.models.video_vae_v3.modules.attn_video_vae")


def fail(reason: str) -> None:
    print(f"error: {reason}", file=sys.stderr, flush=True)
    sys.exit(1)


def split_argv(argv: list) -> tuple:
    """自分の引数(-- の前)と CLI の引数(-- の後)に分ける → (自分の引数, CLI の引数の並び)。-- が無ければ全部 CLI の引数。"""
    if "--" in argv:
        i = argv.index("--")
        own, rest = argv[:i], argv[i + 1:]
    else:
        own, rest = [], list(argv)
    p = argparse.ArgumentParser(description="SeedVR2 の CLI を、VAE の分割上限(GiB)を差し替えて動かす。-- の後は inference_cli.py の引数")
    p.add_argument("--vae-mem", type=float, default=DEFAULT_VAE_MEM, help="VAE の conv_max_mem / norm_max_mem(GiB。既定 0.5)")
    return p.parse_args(own), rest


def patch_vae_memory_limit(limit: float) -> list:
    """VAE の set_memory_limit を、設定ファイルの値ではなく limit で呼ぶようにする。差し替えたクラスの名前を返す。"""
    import importlib
    patched = []
    for name in VAE_MODULES:
        mod = importlib.import_module(name)
        for attr in dir(mod):
            cls = getattr(mod, attr)
            fn = cls.__dict__.get("set_memory_limit") if isinstance(cls, type) else None
            if fn is None or "conv_max_mem" not in inspect.signature(fn).parameters:
                continue        # 1 つの値だけ受ける層(causal_inflation_lib)は、上の set_memory_limit から呼ばれる

            def make(orig):
                def set_memory_limit(self, conv_max_mem=None, norm_max_mem=None):
                    return orig(self, limit, limit)
                return set_memory_limit
            cls.set_memory_limit = make(fn)
            patched.append(f"{name.rsplit('.', 1)[-1]}.{attr}")
    return patched


def main() -> None:
    args, rest = split_argv(sys.argv[1:])
    cli = Path.cwd() / "inference_cli.py"
    if not cli.is_file():
        fail(f"SeedVR2 の本体(inference_cli.py)が見つかりません: {Path.cwd()}。編集タブの「入れる」でもう一度入れてください")
    sys.path.insert(0, os.getcwd())         # CLI と同じく、本体の src を import できるように
    if abs(args.vae_mem - DEFAULT_VAE_MEM) > 1e-9:
        try:
            patched = patch_vae_memory_limit(args.vae_mem)
        except ImportError as e:
            fail(f"SeedVR2 の環境が壊れています({e})。編集タブの「入れる」でもう一度入れてください")
        print(f"[upscale_seedvr2] VAE memory_limit = {args.vae_mem:g} GiB ({', '.join(patched) or 'none'})", flush=True)
    sys.argv = [str(cli), *rest]
    runpy.run_path(str(cli), run_name="__main__")       # CLI の sys.exit はそのまま、この子プロセスの終了コードになる


if __name__ == "__main__":
    main()
