# Copyright 2026 YUZUKI. Licensed under the Apache License, Version 2.0.
# SPDX-License-Identifier: Apache-2.0
"""[llm] tools = "core": 小さい LLM 向けに、LLM へ出すツールを制作に要るものだけに絞る。"""
from dataclasses import replace

from yuzu_agent import agent as A
from yuzu_agent.config import Config


def _config(tmp_path):
    cfg = tmp_path / "config.toml"
    cfg.write_text('[llm]\nprovider = "studio"\n[studio]\nroot = "' + str(tmp_path) + '"\nurl = "http://127.0.0.1:8700"\n', encoding="utf-8")
    return Config.load(cfg)


class _Mcp:
    tools = {n: {"inputSchema": {"type": "object", "properties": {}}, "description": n} for n in A.READ_ONLY | A.MUTATING | {"check_character", "upload_media"}}


def _agent(config, tools):
    return A.Agent(replace(config, tools=tools), None, _Mcp(), None, None)


def test_core_tools_are_a_subset_and_small(tmp_path):
    config = _config(tmp_path)
    full = {t["function"]["name"] for t in _agent(config, "full").schemas()}
    core = {t["function"]["name"] for t in _agent(config, "core").schemas()}
    assert core == A.CORE_TOOLS and core < full
    assert len(core) <= 24 and {"create_music_video", "retry_scene", "record_scene_check", "compare_character", "analyze_materials"} <= core
    assert "upload_media" not in full                      # もともと LLM には出していない
    assert A.MAX_CALLS["core"] == 3 and A.MAX_CALLS["full"] == 4
