# Copyright 2026 YUZUKI. Licensed under the Apache License, Version 2.0.
# SPDX-License-Identifier: Apache-2.0
"""コードと分けて持つ制作の知識(skills/*.md)が system prompt に入ること。"""
import os
from unittest import mock

from yuzu_agent import agent, skills


def test_skill_files_are_loaded_in_order_without_the_license_or_copyright_comment():
    files = [p.name for p in skills.skill_files()]
    assert files == sorted(files) and files[0].startswith("10-") and "LICENSE.md" not in files
    text = skills.load_skills()
    assert "<!--" not in text and "CC BY-NC-SA" not in text
    assert "# 制作の段取り" in text and "# 品質確認" in text and "# 仕上げ" in text
    assert text.index("# 制作の段取り") < text.index("# 品質確認")


def test_system_prompt_is_core_plus_skills():
    assert agent.SYSTEM.startswith(agent.CORE)
    assert "record_scene_check" in agent.SYSTEM and "create_music_video" in agent.SYSTEM
    assert "捏造しないでください" in agent.CORE                                   # 安全の規則はコード側に残す


def test_skills_dir_can_be_overridden(tmp_path):
    (tmp_path / "10-a.md").write_text("<!-- c -->\n# A\nalpha", encoding="utf-8")
    (tmp_path / "05-b.md").write_text("# B\nbeta", encoding="utf-8")
    (tmp_path / "LICENSE.md").write_text("license", encoding="utf-8")
    with mock.patch.dict(os.environ, {"YUZU_AGENT_SKILLS": str(tmp_path)}):
        assert skills.load_skills() == "# B\nbeta\n\n# A\nalpha"
