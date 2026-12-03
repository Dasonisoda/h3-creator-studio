# Copyright 2026 YUZUKI. Licensed under the Apache License, Version 2.0.
# SPDX-License-Identifier: Apache-2.0
import tempfile
import types
import unittest
from pathlib import Path

from studio import lite_setup


class RecommendTest(unittest.TestCase):
    def test_small_pc_gets_lite(self):
        self.assertEqual(lite_setup.recommend(8192, 16, 300)[0], "lite")        # VRAM 8GB
        self.assertEqual(lite_setup.recommend(24576, 16, 300)[0], "lite")       # RAM 16GB
        self.assertEqual(lite_setup.recommend(24576, 64, 120)[0], "lite")       # 空き 120GB
        self.assertEqual(lite_setup.recommend(24576, 64, 300)[0], "full")
        self.assertEqual(lite_setup.recommend(None, None, None)[0], "full")     # 分からなければフル(聞くのは呼び出し側)
        self.assertIn("VRAM", lite_setup.recommend(6144, 64, 300)[1])

    def test_hf_url_and_files(self):
        self.assertEqual(lite_setup.hf_url(lite_setup.H3_VAE),
                         "https://huggingface.co/unsloth/MiniMax-H3-GGUF/resolve/babc040eff0084465460ead58fdb8ec44296f8dd/vae/minimax_h3_video_vae_fp16.safetensors")
        self.assertEqual({f.dest.split("/")[1] for f in lite_setup.SDCPP_FILES}, {"diffusion_models", "text_encoders", "vae"})
        self.assertEqual(len(lite_setup.ACECPP_FILES), 4)


class TomlSectionTest(unittest.TestCase):
    def test_write_section_adds_and_replaces(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "studio.local.toml"
            p.write_text("[components.h3]\ndir = '/x'\n", encoding="utf-8")
            lite_setup.write_toml_section(p, "edition", {"lite": True, "image": "sdcpp"})
            text = p.read_text(encoding="utf-8")
            self.assertIn("[edition]\nlite = true\nimage = 'sdcpp'\n", text)
            self.assertTrue(text.startswith("[components.h3]\ndir = '/x'\n"))
            lite_setup.write_toml_section(p, "edition", {"lite": False})
            text = p.read_text(encoding="utf-8")
            self.assertIn("lite = false", text)
            self.assertNotIn("lite = true", text)
            self.assertIn("image = 'sdcpp'", text)       # 触っていないキーは残る
            import tomllib
            self.assertEqual(tomllib.loads(text)["edition"], {"lite": False, "image": "sdcpp"})


class WindowsBinariesTest(unittest.TestCase):
    def test_extract_binaries_flattens_and_filters(self):
        import zipfile

        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            archive = d / "x.zip"
            with zipfile.ZipFile(archive, "w") as z:
                z.writestr("sd-master/sd-server.exe", b"exe")
                z.writestr("sd-master/ggml-cuda.dll", b"dll")
                z.writestr("nvidia/cublas/bin/cublas64_13.dll", b"dll13")
                z.writestr("sd-master/README.md", b"doc")
                z.writestr("sd-master/sub/", b"")
            got = lite_setup.extract_binaries(archive, d / "bin")
            self.assertEqual(sorted(got), ["cublas64_13.dll", "ggml-cuda.dll", "sd-server.exe"])
            self.assertEqual((d / "bin" / "cublas64_13.dll").read_bytes(), b"dll13")
            self.assertFalse((d / "bin" / "README.md").exists())
            self.assertEqual(lite_setup.extract_binaries(archive, d / "bin2", suffixes=(".dll",), keep=("ggml-cuda.dll",)), ["ggml-cuda.dll"])

    def test_windows_sources_are_pinned(self):
        self.assertTrue(all(lite_setup.SDCPP_WIN_TAG in u for u in lite_setup.SDCPP_WIN_ZIPS))
        self.assertEqual(lite_setup.SDCPP_WIN_ZIPS[0].rsplit("/", 1)[1], "sd-master-b3319c0-bin-win-cuda12-x64.zip")   # 上流の実際の名前
        self.assertIn("ace-server.exe", lite_setup.ACECPP_WIN_FILES)
        self.assertTrue(all(u.endswith("win_amd64.whl") for u in lite_setup.CUDA13_WHEELS))


class BuildStepsTest(unittest.TestCase):
    def test_skips_when_binary_exists(self):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            (d / "bin").mkdir()
            (d / "bin" / "sd-server").write_text("")
            tools = types.SimpleNamespace(Step=lambda label, argv, cwd=".", env=None: (label, argv))
            self.assertEqual(lite_setup.cpp_build_steps("sdcpp", d, lite_setup.SDCPP_URL, ["sd-server"], ["-DSD_CUDA=ON"], tools), [])


if __name__ == "__main__":
    unittest.main()
