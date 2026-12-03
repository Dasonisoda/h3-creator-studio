# Copyright 2026 YUZUKI. Licensed under the Apache License, Version 2.0.
# SPDX-License-Identifier: Apache-2.0
"""ライト版の setup(docs/LITE.md)。scripts/setup.py から呼ばれる。

- 判定: VRAM 16GB 未満・CPU メモリ 30GB 未満・ディスクの空き 145GB 未満のどれかならライト版をすすめる(`recommend`)。
- 入れるもの: sdcpp(stable-diffusion.cpp + FLUX 3 Klein の GGUF)、acecpp(acestep.cpp + ACE-Step 1.5 の GGUF)、
  h3(エンジンと venv、小物、Kijai の W4A8 → キャッシュ、unsloth の fp16 VAE → diffusers 形式)。
  読み上げ・同梱 LLM・MV の道具は今までの手順(setup.py)で入れる。
- 終わりに: 目印 LITE、studio.local.toml の [edition] と [components.h3.env] H3_PROFILE = "lite"。
C++ のエンジンは Linux ではソースからビルドする(cmake と CUDA が要る)。Windows のビルド済みは未対応(要: 配布物)。
setup.py の道具(say / ask_yes / run_step / Step / download / git_clone / write_local_env)は `tools` で受け取る(循環 import を避ける)。
"""
from __future__ import annotations

import hashlib
import re
import shutil
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from . import edition
from .config import Settings

LITE_VRAM_BELOW_GIB = 16.0
LITE_RAM_BELOW_GIB = 30.0
LITE_DISK_BELOW_GIB = 145.0
NEED_DISK_GIB, NEED_DISK_NO_REF_GIB = 61, 48        # ライト版に要るディスク(入れ終わった後の大きさ。変換の一時領域は山を越えない)

HF = "https://huggingface.co"
SDCPP_URL = "https://github.com/leejet/stable-diffusion.cpp.git"
ACECPP_URL = "https://github.com/ServeurpersoCom/acestep.cpp.git"


@dataclass(frozen=True)
class Download:
    repo: str
    file: str
    revision: str
    sha256: str
    dest: str                 # 部品のフォルダからの相対


# 2026-11-30 に確かめた revision と sha256(docs/LITE.md、minimax-h3/docs/w4a8-file-streaming-20261130.md)
SDCPP_FILES = (
    Download("unsloth/flux-3-image-klein-GGUF", "flux-3-image-klein-Q4_K_M.gguf", "12ef13ce92", "", "models/diffusion_models/flux-3-image-klein-Q4_K_M.gguf"),
    Download("Qwen/Qwen3-VL-4B-Instruct-GGUF", "Qwen3VL-4B-Instruct-Q4_K_M.gguf", "1cd86afb9a", "", "models/text_encoders/Qwen3VL-4B-Instruct-Q4_K_M.gguf"),
    Download("unsloth/flux-3-image-klein-FP8", "vae/diffusion_pytorch_model.safetensors", "affde32464",
             "d64f3a68e1cc4f9f4e29b6e0da38a0204fe9a49f2d4053f0ec1fa1ca02f9c4b5", "models/vae/flux3-vae.safetensors"),
)
ACECPP_FILES = tuple(Download("Serveurperso/ACE-Step-1.5-GGUF", f, "666ac70204440867d8c01ba4b119cc79c95b370a", sha, "models/" + f) for f, sha in (
    ("acestep-v15-turbo-Q4_K_M.gguf", "55b4d8514850f3d0f82536f37e99673aaf48df802b5ae5b153eea32a2e2daa5e"),
    ("acestep-5Hz-lm-0.6B-Q8_0.gguf", "bdaf9e292d4470f31c19cafeaca1b74936a114667e3a85e5d33b65247e9908ec"),
    ("Qwen3-Embedding-0.6B-Q8_0.gguf", "972f23255e46adfe744a0eb9a0039f3c63988f65753b0968d776e8b27168c321"),
    ("vae-BF16.gguf", "0599862ac5d15cd308e1d2e368373aea6c02e25ebd1737ad4a4562a0901b0ef8"),
))
KIJAI_REV = "43680538b2fc75274b1852b41b1e9cc7956b5dfb"
H3_BASE = Download("Kijai/MiniMax-H3-experimental", "minimax_h3_fl2va_pruned_w4a8_mixed.safetensors", KIJAI_REV,
                   "01aa7b92c007c599890461c325f9b7e3c96fb06c36f242f95b62f7f20e538dec", "models/kijai/minimax_h3_fl2va_pruned_w4a8_mixed.safetensors")
H3_REF = Download("Kijai/MiniMax-H3-experimental", "minimax_h3_ref2va_pruned_w4a8_mixed.safetensors", KIJAI_REV,
                  "de2c6c29c4ee702b45e48e40daae3834aeee58ab681c732d9152589a87c89910", "models/kijai/minimax_h3_ref2va_pruned_w4a8_mixed.safetensors")
H3_VAE = Download("unsloth/MiniMax-H3-GGUF", "vae/minimax_h3_video_vae_fp16.safetensors", "babc040eff0084465460ead58fdb8ec44296f8dd",
                  "7c1f131492e7eddacaac9069a61b81bdd39de5cc96561e677c5eab1cdce5e522", "models/unsloth/minimax_h3_video_vae_fp16.safetensors")
# H3 の小物(HF キャッシュに。fp32 の映像 VAE(10.4GB)は取らない: fp16 版を unsloth から変換して使う)
H3_SMALL = {
    "MiniMaxAI/MiniMax-H3": ["*.json", "audio_vae/*", "scheduler/*", "audio_scheduler/*", "tokenizer/*", "processor/*",
                             "text_encoder/*.json", "transformer/config.json", "transformer/*.index.json", "vae/config.json"],
    "multimodalart/MiniMax-H3-Pruned": ["transformer_ref/config.json", "transformer_ref/modeling_minimax_h3_pruned.py",
                                        "transformer_ref/adaln_affine.safetensors", "transformer_ref/diffusion_pytorch_model.safetensors.index.json"],
    "Qwen/Qwen3-VL-4B-Instruct": None,
    "NicoLab28/ClipProj-MiniMax-H3": ["mmh3-4b-ClipProj.safetensors"],
    "lightx2v/Minimax-h3-Turbo": ["minimax_h3_fl2v_turbo_4step_v1.0_768p_bf16.safetensors", "minimax_h3_ref2v_turbo_4step_v1.0_768p_bf16.safetensors"],
}
# Windows のビルド済み(2026-11-30 に確認)。zip / wheel から exe と dll を bin/ に取り出す。
#   stable-diffusion.cpp: 上流のリリース(開発機で試した b3319c0 と同じ)。CUDA 12 のランタイム(cudart / cublas)は別の zip
#   acestep.cpp: 作者の配布(GitHub にリリースが無い。版の印が無いので、取得した日付を source.txt に残す)。CUDA 13 の cuBLAS を
#   要求するので NVIDIA の PyPI の wheel(zip)から dll を取り出す。ドライバが CUDA 13 に満たない PC では ggml-vulkan.dll に落ちる
SDCPP_WIN_TAG = "master-1158-b3319c0"
SDCPP_WIN_ZIPS = (
    f"https://github.com/leejet/stable-diffusion.cpp/releases/download/{SDCPP_WIN_TAG}/sd-master-{SDCPP_WIN_TAG.split('-')[-1]}-bin-win-cuda12-x64.zip",
    f"https://github.com/leejet/stable-diffusion.cpp/releases/download/{SDCPP_WIN_TAG}/cudart-sd-bin-win-cu12-x64.zip",
)
ACECPP_WIN_BASE = "https://www.serveurperso.com/temp/acestep.cpp-win64/build/Release/"
ACECPP_WIN_FILES = ("ace-server.exe", "ggml.dll", "ggml-base.dll", "ggml-cuda.dll", "ggml-vulkan.dll", "ggml-cpu-x64.dll", "ggml-cpu-sse42.dll",
                    "ggml-cpu-sandybridge.dll", "ggml-cpu-haswell.dll", "ggml-cpu-skylakex.dll", "ggml-cpu-cannonlake.dll",
                    "ggml-cpu-cascadelake.dll", "ggml-cpu-icelake.dll", "ggml-cpu-alderlake.dll")
CUDA13_WHEELS = (
    "https://files.pythonhosted.org/packages/12/39/e1b1b4adb8b171894d9a89035df0596d448cf73dc403802d24dbe30cc0be/nvidia_cublas-13.10.0.20-py3-none-win_amd64.whl",
    "https://files.pythonhosted.org/packages/35/99/e07dd9565d2e0317c1a62ff39ae9fc0542c048f74bcfc777c8be97710347/nvidia_cuda_runtime-13.5.37-py3-none-win_amd64.whl",
)
FLUX_LICENSE_NOTE = (
    "FLUX 3 Klein の重みは Black Forest Labs の FLUX Kommunity License です(配布元が unsloth でもライセンスは同じ)。\n"
    "  非商用は可。年商 500 万ドル未満なら生成物の商用利用も可。モデルの再配布や商用の fine-tune は別。\n"
    "  原文: https://huggingface.co/black-forest-labs/flux-3-image-klein")


def recommend(vram_mib: Optional[int], ram_gib: Optional[float], free_gib: Optional[float]) -> tuple:
    """("lite"|"full", 理由)。分からない値は見ない。"""
    reasons = []
    if vram_mib is not None and vram_mib / 1024 < LITE_VRAM_BELOW_GIB:
        reasons.append(f"VRAM {vram_mib / 1024:.1f}GB")
    if ram_gib is not None and ram_gib < LITE_RAM_BELOW_GIB:
        reasons.append(f"CPU メモリ {ram_gib:.0f}GB")
    if free_gib is not None and free_gib < LITE_DISK_BELOW_GIB:
        reasons.append(f"ディスクの空き {free_gib:.0f}GB")
    if reasons:
        return "lite", "、".join(reasons)
    return "full", "VRAM・CPU メモリ・ディスクに余裕がある"


def hf_url(d: Download) -> str:
    return f"{HF}/{d.repo}/resolve/{d.revision}/{d.file}"


def sha256_of(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(64 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def write_toml_section(path: Path, section: str, entries: dict) -> None:
    """studio.local.toml の [section] に entries を書く(節が無ければ足す。同じキーは置き換える)。"""
    lines = path.read_text(encoding="utf-8").splitlines() if path.is_file() else []
    head = f"[{section}]"
    bare = [re.sub(r"\s*#.*$", "", ln).strip() for ln in lines]

    def fmt(v):
        if isinstance(v, bool):
            return "true" if v else "false"
        if isinstance(v, (int, float)):
            return str(v)
        return "'" + str(v).replace("'", "''") + "'"
    if head in bare:
        i = bare.index(head)
        j = next((k for k in range(i + 1, len(lines)) if bare[k].startswith("[")), len(lines))
        body = [ln for ln in lines[i + 1:j] if not any(re.match(rf"\s*{re.escape(k)}\s*=", ln) for k in entries)]
        lines = lines[:i + 1] + [f"{k} = {fmt(v)}" for k, v in entries.items()] + body + lines[j:]
    else:
        if lines and lines[-1].strip():
            lines.append("")
        lines += [head] + [f"{k} = {fmt(v)}" for k, v in entries.items()]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def extract_binaries(archive: Path, bin_dir: Path, suffixes=(".exe", ".dll"), keep=None) -> list:
    """zip(wheel も zip)の中の exe / dll をフォルダ構造を捨てて bin_dir に取り出す。keep があればその名前だけ。取り出した名前を返す。"""
    import zipfile

    bin_dir.mkdir(parents=True, exist_ok=True)
    names = []
    with zipfile.ZipFile(archive) as z:
        for info in z.infolist():
            leaf = Path(info.filename).name
            if info.is_dir() or not leaf.lower().endswith(tuple(suffixes)) or (keep and leaf not in keep):
                continue
            with z.open(info) as src, open(bin_dir / leaf, "wb") as dst:
                shutil.copyfileobj(src, dst, 1 << 20)
            names.append(leaf)
    return names


def install_windows_binaries(name: str, d: Path, tools) -> None:
    """Windows: ビルド済みを取得して bin/ に置く(sdcpp は上流の zip 2 つ、acecpp は作者の配布 + CUDA 13 の dll)。"""
    bin_dir, tmp = d / "bin", d / "download"
    tmp.mkdir(parents=True, exist_ok=True)
    if name == "sdcpp":
        for url in SDCPP_WIN_ZIPS:
            archive = tmp / url.rsplit("/", 1)[1]
            if not archive.is_file():
                tools.say(f"  取得: {url}")
                tools.download(url, archive)
            got = extract_binaries(archive, bin_dir)
            tools.say(f"  {archive.name}: {len(got)} 個の exe / dll を bin/ へ")
        (d / "bin" / "source.txt").write_text(f"stable-diffusion.cpp {SDCPP_WIN_TAG} (upstream release)\n", encoding="utf-8")
    else:
        for leaf in ACECPP_WIN_FILES:
            dest = bin_dir / leaf
            if not dest.is_file():
                tools.download(ACECPP_WIN_BASE + leaf, dest)
        tools.say(f"  acestep.cpp の Windows 版 {len(ACECPP_WIN_FILES)} 個を bin/ へ({ACECPP_WIN_BASE})")
        for url in CUDA13_WHEELS:
            archive = tmp / url.rsplit("/", 1)[1]
            if not archive.is_file():
                tools.say(f"  取得: CUDA 13 のランタイム {archive.name}")
                tools.download(url, archive)
            got = extract_binaries(archive, bin_dir, suffixes=(".dll",))
            tools.say(f"  {archive.name}: {len(got)} 個の dll を bin/ へ")
        import time
        (d / "bin" / "source.txt").write_text(f"acestep.cpp Windows build from {ACECPP_WIN_BASE} fetched {time.strftime('%Y-%m-%d')}\n"
                                               "CUDA 13 runtime dlls from PyPI nvidia-cublas 13.10.0.20 / nvidia-cuda-runtime 13.5.37\n", encoding="utf-8")
    shutil.rmtree(tmp, ignore_errors=True)


def cpp_build_steps(name: str, d: Path, url: str, targets: list, extra_cmake: list, tools) -> list:
    """Linux: git clone → cmake(CUDA)→ build。Windows: ビルド済みを取得(その場で終わる)。実行ファイルがあれば空。"""
    exe = {"sdcpp": "src/build/bin/sd-server", "acecpp": "src/build/ace-server"}[name]
    if (d / exe).is_file() or (d / "bin" / Path(exe).name).is_file() or (d / "bin" / (Path(exe).name + ".exe")).is_file():
        return []
    if sys.platform == "win32":
        install_windows_binaries(name, d, tools)
        return []
    for tool in ("git", "cmake"):
        if shutil.which(tool) is None:
            raise RuntimeError(f"{name}: {tool} が見つかりません(sudo apt install {tool})")
    nvcc = shutil.which("nvcc") or next((str(p) for p in sorted(Path("/usr/local").glob("cuda*/bin/nvcc"), reverse=True)), None)
    if nvcc is None:
        raise RuntimeError(f"{name}: CUDA の nvcc が見つかりません(CUDA Toolkit を入れるか、/usr/local/cuda*/bin/nvcc)")
    steps = []
    if not (d / "src" / "CMakeLists.txt").is_file():
        steps.append(tools.Step(f"{name}: 取得(git clone)", ["git", "clone", "--recursive", "--depth", "1", url, "src"]))
    steps.append(tools.Step(f"{name}: ビルドの設定(cmake)", ["cmake", "-S", "src", "-B", "src/build", "-DCMAKE_BUILD_TYPE=Release",
                                                            f"-DCMAKE_CUDA_COMPILER={nvcc}"] + extra_cmake))
    steps.append(tools.Step(f"{name}: ビルド(cmake --build、10 分前後)", ["cmake", "--build", "src/build", "--config", "Release", "-j", "8"]
                            + sum((["--target", t] for t in targets), [])))
    return steps


def fetch(d: Download, comp_dir: Path, tools, label: str) -> Path:
    """取得して(あれば飛ばす)、sha256 が分かっているものは確かめる。"""
    dest = comp_dir / d.dest
    if dest.is_file():
        tools.say(f"  {label}: あります({dest.name})")
        return dest
    tools.say(f"  {label}: {d.repo} の {d.file} を取得します")
    tools.download(hf_url(d), dest)
    if d.sha256:
        got = sha256_of(dest)
        if got != d.sha256:
            dest.unlink()
            raise RuntimeError(f"{label}: 取得したファイルの sha256 が合いません({got[:12]}… ≠ {d.sha256[:12]}…)。もう一度実行してください")
    return dest


def install_sdcpp(cfg: Settings, tools, accept_license: bool) -> bool:
    d = cfg.component_dir("sdcpp")
    d.mkdir(parents=True, exist_ok=True)
    tools.say("\n[sdcpp] FLUX 3 Klein(画像、stable-diffusion.cpp)")
    for step in cpp_build_steps("sdcpp", d, SDCPP_URL, ["sd-server"], ["-DSD_CUDA=ON"], tools):
        if not tools.run_step(step, d):
            return False
    if not all((d / f.dest).is_file() for f in SDCPP_FILES):
        tools.say("  " + FLUX_LICENSE_NOTE)
        if not accept_license and not tools.ask_yes("  FLUX Kommunity License に同意して、重みを取得しますか?"):
            return False
    for f, label in zip(SDCPP_FILES, ("本体(GGUF Q4_K_M、3.7GB)", "テキストエンコーダ(Qwen3-VL-4B Q4_K_M、2.5GB)", "VAE(0.3GB)")):
        fetch(f, d, tools, label)
    return True


def install_acecpp(cfg: Settings, tools) -> bool:
    d = cfg.component_dir("acecpp")
    d.mkdir(parents=True, exist_ok=True)
    tools.say("\n[acecpp] ACE-Step 1.5(音楽、acestep.cpp)")
    for step in cpp_build_steps("acecpp", d, ACECPP_URL, ["ace-server"], ["-DGGML_CUDA=ON"], tools):
        if not tools.run_step(step, d):
            return False
    for f in ACECPP_FILES:
        fetch(f, d, tools, f.file)
    return True


def h3_python(d: Path) -> str:
    return str(d / ("venv\\Scripts\\python.exe" if sys.platform == "win32" else "venv/bin/python"))


def install_h3_lite(cfg: Settings, tools, want_ref: bool) -> bool:
    """エンジンの venv は setup.py 側で作ってあること(component_steps("h3", models=False))。ここは重みだけ。"""
    from huggingface_hub import hf_hub_download, snapshot_download

    d = cfg.component_dir("h3")
    py = h3_python(d)
    tools.say("\n[h3] MiniMax-H3(動画)のライト版の重み")
    tools.say("  小物(設定・音声 VAE・投影テキストエンコーダ・turbo LoRA)を HF キャッシュへ")
    for repo, patterns in H3_SMALL.items():
        if patterns is None:
            snapshot_download(repo)
        elif len(patterns) == 1 and "*" not in patterns[0]:
            hf_hub_download(repo, patterns[0])
        elif all("*" not in p for p in patterns):
            for p in patterns:
                hf_hub_download(repo, p)
        else:
            snapshot_download(repo, allow_patterns=patterns)
    for dl, cache in ((H3_BASE, "transformer_base_pruned_ck_w4a8"),) + (((H3_REF, "transformer_ref_pruned_ck_w4a8"),) if want_ref else ()):
        out = d / "models" / "prequant" / cache / "pruned_ck_w4a8_state.safetensors"
        if out.is_file():
            tools.say(f"  {cache}: あります")
            continue
        src = fetch(dl, d, tools, f"{cache} の元(Kijai の W4A8、{dl.file})")
        step = tools.Step(f"h3: {cache} に変換(scripts/convert_kijai_w4a8.py)",
                          [py, "scripts/convert_kijai_w4a8.py", "--src", str(src), "--dst", str(out.parent),
                           "--source-revision", dl.revision, "--sha256"])
        if not tools.run_step(step, d):
            return False
        src.unlink(missing_ok=True)
    vae_out = d / "models" / "vae_fp16" / "diffusion_pytorch_model.safetensors"
    if vae_out.is_file():
        tools.say("  映像 VAE(fp16): あります")
    else:
        src = fetch(H3_VAE, d, tools, "映像 VAE(unsloth の fp16、5.2GB)")
        step = tools.Step("h3: 映像 VAE を diffusers 形式に変換(scripts/convert_comfy_vae_fp16.py)",
                          [py, "scripts/convert_comfy_vae_fp16.py", "--src", str(src), "--dst", str(vae_out.parent),
                           "--source-revision", H3_VAE.revision, "--sha256"])
        if not tools.run_step(step, d):
            return False
        src.unlink(missing_ok=True)
    shutil.rmtree(d / "models" / "kijai", ignore_errors=True)
    shutil.rmtree(d / "models" / "unsloth", ignore_errors=True)
    return True


def finish(cfg: Settings, local_toml: Path, tools) -> None:
    """ライト版の印: 目印ファイル、[edition]、動画のエンジンの級。"""
    edition.set_marker(Path(cfg.root), True)
    write_toml_section(local_toml, "edition", {"lite": True, "image": "sdcpp", "music": "acecpp"})
    tools.write_local_env(local_toml, "h3", "H3_PROFILE", "lite")
    tools.say("\nライト版として設定しました(LITE の目印、studio.local.toml の [edition] と [components.h3.env] H3_PROFILE = 'lite')。"
              "\nフル版に上げるには: setup --only h3image,ace(約 150GB)。画像・音楽の部品が切り替わり、名前が「YUZU Creator Studio」に戻ります。")
