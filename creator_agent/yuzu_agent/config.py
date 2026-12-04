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
    tools: str = "full"           # "full" = 全ツール(43)。"core" = 制作に要る 24 個だけ(小さい LLM 向け。実測の目安は 10〜15 個、並列は 3 つまで)
    context_tokens: int = 0       # LLM の文脈長(トークン)。0 = 大きい(履歴は 65000 文字まで)。provider = "studio" では studio が返す値を使う
    thinking: str = "auto"        # "auto" = provider "studio" なら要求ごとに思考を ON(chat_template_kwargs.enable_thinking)、"openai" なら触らない。"on" / "off" で固定
    stream: bool = True           # 返事を流れて出す(stream)。対応しない接続先は自動で stream なしに戻る。false で常に stream なし
    vision_trust: str = "auto"    # LLM の画像の判定をどこまで信じるか。"auto" = studio の同梱 LLM が E4B なら参考扱い(low)、それ以外は high。"low" / "high" で固定
    auto_approve: bool = False    # 新しい会話の「おまかせ(自動実行)」の既定。ON でも削除・中止は聞き、生成の開始は 1 時間 6 回まで(agent.py の AUTO_LIMIT_PER_HOUR)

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
                   "core" if str(llm.get("tools", "full")).strip().lower() == "core" else "full",
                   max(0, int(llm.get("context_tokens", 0) or 0)),
                   str(llm.get("thinking", "auto")).strip().lower() if str(llm.get("thinking", "auto")).strip().lower() in ("auto", "on", "off") else "auto",
                   bool(llm.get("stream", True)),
                   str(llm.get("vision_trust", "auto")).strip().lower() if str(llm.get("vision_trust", "auto")).strip().lower() in ("auto", "low", "high") else "auto",
                   bool(app.get("auto_approve", False)))

    def wants_thinking(self):
        """要求に enable_thinking = true を付けるか。Gemma 4 は思考 ON でツール呼び出しが正確になる(2026-12-03: E4B / 12B は思考 OFF だと本文に書くだけで呼ばない)。
        llama-server は --reasoning off でも要求ごとの指定が勝ち、思考は reasoning_content に分かれる(studio は --reasoning-format auto を常に付ける)。"""
        return self.thinking == "on" or (self.thinking == "auto" and self.provider == "studio")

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
