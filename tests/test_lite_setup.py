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
