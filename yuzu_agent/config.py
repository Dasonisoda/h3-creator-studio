# Copyright 2026 YUZUKI. Licensed under the Apache License, Version 2.0.
# SPDX-License-Identifier: Apache-2.0
from dataclasses import dataclass
import os
from pathlib import Path
import tomllib

ROOT = Path(__file__).resolve().parent.parent


@dataclass
class Config:
    base_url: str
    model: str
    api_key_file: Path            # provider = "studio" のときは使わない(Path("") が入る)
    studio_root: Path
    studio_url: str
    data_dir: Path
    port: int = 8710
    timeout: float = 180
    max_tokens: int = 8192
    retry_max_tokens: int = 16384
    min_free_gib: float = 5
    provider: str = "openai"      # "openai" = [llm] の base_url / model を使う。"studio" = YUZU Creator Studio の同梱 LLM(POST <studio url>/api/llm/ensure で口を得る)
    tools: str = "full"           # "full" = 全ツール(43)。"core" = 制作に要る 18 個だけ(小さい LLM 向け。実測の目安は 10〜15 個、並列は 3 つまで)

    @classmethod
    def load(cls, path: Path | None = None):
        path = path or Path(os.environ.get("YUZU_AGENT_CONFIG", ROOT / "config.toml"))
        with path.open("rb") as f:
            d = tomllib.load(f)
        llm, studio, app = d.get("llm", {}), d["studio"], d.get("app", {})
        provider = str(llm.get("provider", "openai")).strip().lower()
        if provider == "studio":                      # 接続先とモデルは studio に毎回聞く(studio が LLM を起動し、口を返す)
            llm = {"base_url": "", "model": "", "api_key_file": "", **llm}
        data = Path(app.get("data_dir", "data"))
        if not data.is_absolute():
            data = path.resolve().parent / data
        return cls(llm["base_url"].rstrip("/"), llm["model"], Path(llm["api_key_file"]).expanduser(),
                   Path(studio["root"]).expanduser().resolve(), studio["url"], data,
                   app.get("port", 8710), llm.get("timeout_seconds", 180),
                   max(1024,min(int(llm.get('max_tokens',8192)),16384)),
                   max(1024,min(int(llm.get('retry_max_tokens',16384)),32768)),
                   max(1,min(float(app.get('min_free_gib',5)),1024)), provider,
                   "core" if str(llm.get("tools", "full")).strip().lower() == "core" else "full")

    def api_key(self) -> str:
        if self.provider == "studio":
            return ""
        key = os.environ.get("YUZU_AGENT_API_KEY", "").strip()
        if not key:
            try:
                key = self.api_key_file.read_text().strip()
            except OSError:
                raise RuntimeError("APIキーファイルを読み取れません。config.tomlを確認してください。") from None
        if not key or "\n" in key or "\r" in key:
            raise RuntimeError("APIキーは空でない1行の文字列で指定してください。")
        return key

    def redact(self, value: str) -> str:
        try:
            key = self.api_key()
        except RuntimeError:
            return value
        if not key:          # provider = "studio" などキーが無いとき。"" を置き換えると全文字の間に [REDACTED] が入り、JSON が壊れる(2026-12-03)
            return value
        return value.replace(key, "[REDACTED]")
