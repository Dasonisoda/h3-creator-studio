# Copyright 2026 YUZUKI. Licensed under the Apache License, Version 2.0.
# SPDX-License-Identifier: Apache-2.0
"""制作の知識(スキル)の読み込み: skills/*.md をファイル名の順につないで system prompt の後半にする。

コード(Apache-2.0)と知識(skills/: CC BY-NC-SA 4.0 + 個人への追加許諾)を分けて持つための境界。環境変数 YUZU_AGENT_SKILLS で
別のフォルダを指せる(試験用)。.md の先頭の HTML コメント(著作権表示)は LLM に渡さない。"""
from __future__ import annotations

import os
import re
from pathlib import Path

DEFAULT_DIR = Path(__file__).resolve().parent.parent / "skills"
_COMMENT = re.compile(r"^\s*<!--.*?-->\s*\n?", re.S)


def skills_dir() -> Path:
    return Path(os.environ.get("YUZU_AGENT_SKILLS") or DEFAULT_DIR)


def skill_files(directory: Path | None = None) -> list[Path]:
    d = directory or skills_dir()
    return sorted(p for p in d.glob("*.md") if p.is_file() and p.name.lower() != "license.md")


def load_skills(directory: Path | None = None) -> str:
    """skills/*.md をファイル名の順に結合した文(無ければ空)。"""
    parts = []
    for p in skill_files(directory):
        text = _COMMENT.sub("", p.read_text(encoding="utf-8"), count=1).strip()
        if text:
            parts.append(text)
    return "\n\n".join(parts)
