# YUZU Creator Agent

**日本語** | English below

[YUZU Creator Studio](https://github.com/animede/h3-creator-studio)(画像・動画・音楽・口パク MV・ショート動画をローカルの GPU で作るスタジオ)を、
**会話で動かす制作エージェント**。「この曲とこの画像で縦の MV を作って」「シーン 4 を窓際の引きに直して」と頼むと、スタジオの MCP ツールを使って
素材の解析 → 制作 → 完成後の品質確認 → やり直しまで進めます。生成・変更・削除は必ず**画面の承認カード**を通り、進み具合は画面が監視するので、
LLM を待たせません。ヘッダーの **「おまかせ」** を ON にすると、その会話では承認カードを出さずに実行します(削除・中止だけは聞く。生成の開始は 1 時間に 6 回まで、超えたら承認カードに戻る。実行した操作はタイムラインに「おまかせで実行」の札が残る。`[app] auto_approve = true` で新しい会話の既定を ON に)。

エージェントは「自然言語で頼めて、結果が見える」までに絞っています(Studio の画面と競合する操作は足しません)。画面にあるのは、完成品の欄、進捗、承認カード、おまかせ、自動確認(標準 / すべて / しない)、会話の名前変更と削除、日本語 / English、そして**言葉を入力欄に入れるボタン**(「もう 1 枚」「参照に使う」「テイク比較を頼む」など。送るのはあなた、作るのは LLM)です。返事は流れて表示され、生成の完了はタブを裏にしていても知らせます。

- 入口はブラウザ(http://127.0.0.1:8710)だけ。Discord や CLI はありません。
- LLM は OpenAI 互換の API(llama.cpp の llama-server を想定)。**画像入力**(品質確認で生成物のコマを見る)に対応したモデルが要ります。
  **基準の LLM は Gemma 4 26B A4B**(IQ3_S、思考 ON。VRAM 8GB 級でも RAM 30GB 以上なら動く。[docs/llm-validation-20261202.md](docs/llm-validation-20261202.md))。
  RAM 30GB 未満の PC では Gemma 4 E4B(または 12B)で**縮退して**動きます: ツールを 18 個に絞り、画像の判定は「参考」扱い、品質確認の記録は粗くなります([docs/llm-validation-20261203.md](docs/llm-validation-20261203.md))。
- 人物の同一性はスタジオの**顔照合**(insightface)の数値で判定します(LLM の目では当てにならないため。スタジオ側で `setup --only facecheck`)。

## 使い方

**いちばん簡単な入れ方(Windows / Linux 共通)**: YUZU Creator Studio の setup で「制作エージェントも入れますか?」に はい(コマンドなら Windows は `.\setup.bat --agent`、Linux は `./setup.sh --agent`)。スタジオの `components/agent` に入り、設定も書かれ、スタジオを起動すると自動で立ち上がって画面右上の「エージェント」から開けます。LLM はスタジオの同梱 LLM を共有します。以下は、このリポジトリを単体で動かすときの手順です。

1. YUZU Creator Studio を入れて起動しておく(http://127.0.0.1:8700)。
2. `config.example.toml` を `config.toml` に写し、`[llm]`(接続先・モデル名・キーのファイル。スタジオの同梱 LLM を使うなら `provider = "studio"` だけ)と `[studio] root`(スタジオのフォルダ。Windows は `root = 'C:\\Users\\you\\h3-creator-studio'` のように `'` で囲む)を書く。
3. Linux / macOS は `./run.sh`、Windows は `run.bat`(初回は uv で `.venv` を作る。uv が無ければ PowerShell で `irm https://astral.sh/uv/install.ps1 | iex`)。ブラウザで http://127.0.0.1:8710 を開く。`./run.sh doctor` / `run.bat doctor` で接続の診断。
4. 縮退(Gemma 4 E4B / 12B)で使うときは、`config.toml` の `[llm]` に `tools = "core"` を書くと、LLM に出すツールを制作に要る 18 個に絞る(43 個だと E4B は呼び出しを本文に書くだけで呼ばない。studio の `setup --agent` は 26B 以外でこれを書く)。思考は `provider = "studio"` なら要求ごとに自動で ON(`thinking = "on"` で自分の llama-server でも)。履歴は LLM の文脈長(studio が返す。自分の LLM なら `context_tokens`)に収める。実測は [docs/llm-validation-20261203.md](docs/llm-validation-20261203.md)(E4B / 12B、RAM 16GB の PC)と [docs/llm-validation-20261202.md](docs/llm-validation-20261202.md)(26B A4B)。

## 仕組みと知識を分けて持つ

- `yuzu_agent/`: エージェントの仕組み(承認、制作メモ、監視、ツール呼び出し、仕上げ)。**Apache-2.0**。
- `skills/`: 制作の段取り・演出の書き方・品質確認の規則・仕上げの手順という**知識**。system prompt の後半として読み込まれます。
  **CC BY-NC-SA 4.0 + 個人(個人事業主を含む)への営利利用の追加許諾**([skills/LICENSE.md](skills/LICENSE.md))。
  公開モデルの「コードは Apache、重みは別ライセンス」と同じ考え方です。

## ライセンス

コードは Apache License 2.0([LICENSE](LICENSE))、`skills/` は上記。© 2026 YUZUKI(ゆずき)。再配布のときは [NOTICE](NOTICE) を保ち、
このコードで新しいアプリを作るときは「Based on YUZU Creator Agent by YUZUKI」のクレジットを文書と(あれば)About 画面に出してください。
企業や個人事業者の方が営利目的で使われるときは、Issue か X([@uzuki425](https://x.com/uzuki425))で一言お知らせいただけると嬉しいです(お願いであって条件ではありません)。

---

# YUZU Creator Agent (English)

A **conversational production agent** for [YUZU Creator Studio](https://github.com/animede/h3-creator-studio): ask for a music video from a song and
an image, or for scene 4 to be redone as a wide shot at the window, and it drives the studio's MCP tools — material analysis, production,
automatic quality review of the result, retries — with every generating / modifying / deleting step going through an **approval card** in the
browser. Progress is watched by the page, so the LLM never blocks. Switch **"おまかせ" (auto)** on in the header and that conversation runs without approval cards (deletions and cancellations still ask; at most 6 generation starts per hour, then it falls back to cards; every auto-run leaves an "おまかせで実行" note in the timeline; `[app] auto_approve = true` makes it the default for new conversations).

The agent is deliberately limited to "ask in natural language, see the results" (no features that compete with the Studio's own page). The page has the finished outputs, progress, approval cards, auto-run, auto review (Standard / All / Off), chat rename / delete, 日本語 / English, and **buttons that put words into the input box** ("One more", "Use as reference", "Ask for a take comparison" …; you send, the LLM makes it). Replies stream in, and a finished job is announced even when the tab is in the background.

- Browser only (http://127.0.0.1:8710). OpenAI-compatible LLM endpoint (llama.cpp's llama-server); the model must accept **image input** for the review.
  **The baseline LLM is Gemma 4 26B A4B** (IQ3_S, thinking on; runs on an 8GB-class GPU with 30GB+ RAM — see [docs/llm-validation-20261202.md](docs/llm-validation-20261202.md)).
  With less than 30GB RAM the agent **degrades** to Gemma 4 E4B (or 12B): 18 tools, the LLM's visual verdicts are advisory, review records are coarser ([docs/llm-validation-20261203.md](docs/llm-validation-20261203.md)).
- Person identity is judged by the studio's deterministic **face check** (insightface), not by the LLM's eyes.

**Setup**: the easiest way on Windows and Linux is the studio's own setup — answer yes to "install the creator agent?" (or `.\setup.bat --agent` / `./setup.sh --agent`); it lands in the studio's `components/agent`, gets its config written, starts with the studio and opens from the "Agent" button. Standalone: install and start YUZU Creator Studio; copy `config.example.toml` to `config.toml` (LLM endpoint, model id, key file, studio root — on Windows quote the path with `'...'`); `./run.sh` on Linux / macOS, `run.bat` on Windows (both create `.venv` with uv on first run; `doctor` as the argument checks the connection). In degraded mode (Gemma 4 E4B / 12B) set `tools = "core"` under `[llm]` to expose only the 18 production tools (with all 43, E4B writes the call as prose and never makes it; the studio's `setup --agent` writes this for every model but 26B). Thinking is turned on per request automatically with `provider = "studio"` (`thinking = "on"` for your own llama-server), and the history is kept within the LLM's context length (reported by the studio, or `context_tokens` for your own LLM). Measurements: [docs/llm-validation-20261203.md](docs/llm-validation-20261203.md) (E4B / 12B on a 16GB-RAM PC) and [docs/llm-validation-20261202.md](docs/llm-validation-20261202.md) (26B A4B).

**Code and knowledge are licensed separately**: `yuzu_agent/` is Apache-2.0; `skills/` (production workflow, direction writing, review rules,
finishing) is CC BY-NC-SA 4.0 with an additional permission for natural persons, including sole proprietors, to use it commercially
([skills/LICENSE.md](skills/LICENSE.md)) — the same idea as open-weight models. Keep [NOTICE](NOTICE) when redistributing and credit
"Based on YUZU Creator Agent by YUZUKI" in derived applications. Companies using it for profit: a short note (Issue or X @uzuki425) is appreciated.
