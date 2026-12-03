# LLM の検証: 16GB RAM の PC でも制作エージェントを使う — Gemma 4 E4B / 12B(2026-12-03)

26B A4B(RAM 32GB 以上向け)の検証([llm-validation-20261202.md](llm-validation-20261202.md))の続き。RAM 16GB の PC は同梱 LLM が Gemma 4 E4B(Q4_0、約 3GB)のままなので、E4B で制作が通るか、12B(Q4_0、7.2GB)ならどうかを同じ台本で測った。

## 構成

- studio: h3-creator-studio v2.1.0 + 本日の修正、`setup --agent` で入れたエージェント(provider = "studio"、管理役が LLM を起動)、llama.cpp b12475、文脈 16384 トークン
- LLM: `gemma-4-E4B-it-Q4_0.gguf` + `mmproj-gemma-4-E4B-it-Q8_0.gguf` / `gemma-4-12B-it-Q4_0.gguf` + `mmproj-gemma-4-12B-it-Q8_0.gguf`(ggml-org)。思考は `[llm] reasoning = "on"`(`--reasoning on --reasoning-format auto`)
- エージェント: `temperature 0.2`、`parallel_tool_calls false`、承認は全部自動で押す。`tools = "core"` は 18 ツール(全部は 43)
- 台本(同じ 4 ターン、[scenario.py]): 素材解析(曲 51 秒 + 人物写真)→ 本制作へ → 「create_music_video を呼んで」→ 完了後の自動品質確認 → シーン 4 を窓際の引きに retry_scene → 修正後の確認
- H3 は RTX PRO 6000(MV 51 秒・8 シーンで約 10 分)。LLM の速さ: E4B 約 190 t/s、12B 約 130 t/s(同じ GPU)

## 結果

| 走行 | 構成 | 本制作の開始 | 品質確認(record_scene_check) | retry_scene |
|---|---|---|---|---|
| 1 | E4B + 思考 ON + 全 43 ツール | ✗ パラメータを本文に書くだけで呼ばない(3 ターン続けて) | — | ✗ プロジェクト ID を聞き返す |
| 2 | E4B + 思考 ON + 18 ツール | ○ | ✗ `scenes: "1-8"` で型エラー、以後は判定を本文に書くだけ(0/8) | ✗ direction を本文に書くだけ |
| 3 | 12B + 思考 OFF + 18 ツール | ✗ 一度もツールを呼ばない(「解析します。承認をお願いします」で止まる) | — | — |
| 3b | 12B + 思考 ON + 18 ツール | ○(character / concept も解析結果から埋める) | get_project → compare_character ×2 → preview_scenes の途中で **HTTP 400**(16528 トークン > 16384) | ✗(同じ 400) |
| 2c | E4B + 思考 ON + 18 ツール + 下の修正 | ○ | ○ 4/8 を記録(compare_character を通して pass) | **○** 具体的な英語の direction(窓際・振り返り・朝の光・引き)。修正後にシーン 1・4 を再確認 |
| 3c | 12B + 思考 ON + 18 ツール + 下の修正 | ○ | ○ **8/8 を記録**(compare_character 3 回、preview_scenes 4 回)、エラー 0 | **○** 同様。修正後にシーン 4・7・8 を再確認 |

会話全体の時間(生成の待ちを含む): 2c 1,857 秒(台本の 3 ターン目で 2 本目の MV を作ってしまい 2 本を並行生成)、3c 1,402 秒。LLM の 1 ターンは E4B 5〜15 秒、12B 5〜30 秒。

直接の確認: 同じ llama-server にツール 1 個で「create_music_video を呼んで」と送ると、E4B も 12B も正しい呼び出しを返す。つまり失敗はモデルの能力でなく、**ツール数(43)と長い文脈**で起きる。

## 走行 2・3b から入れた修正(エージェント 4 件、studio 2 件)

1. **文脈の予算**(`agent.py` の `history_budget`): studio の `/api/llm/ensure` が `context_tokens` を返し、エージェントは文脈長から system + ツール定義 + 状態メッセージ + 画像 4 枚(1 枚 約 500 トークン、Gemma 4 の mmproj で実測 486)+ 答え 1,536 トークンを引いた残りに履歴を収める。従来は 65,000 文字固定(大きい LLM 前提)で、16384 の LLM では品質確認の途中で溢れた。studio 側は `[llm] ctx` で文脈長を変えられる(既定 16384)。
2. **「本文に書くだけ」の言い直し**(`mentions_tool` / `NOT_EXECUTED_NUDGE`): 本文にツール名を書いたのに呼んでいなければ、1 ターンに 1 回だけ「実行されていません。ツール呼び出しとして出してください」を足し、`tool_choice = "required"` で聞き直す。E4B の retry_scene と record_scene_check はこれで通る。承認が要る操作は承認カードが止めるので、誤った強制は利用者が断れる。
3. **scenes の文字列を配列に**(`parse_int_list`): `"3,4,5"` `"1-8"` `"[3, 4]"` を整数の配列に直す。E4B も 12B も書いた。
4. **tools = "core" を setup が書く**(studio の `setup --agent`): 同梱 LLM が 26B A4B 以外なら、エージェントの `config.toml` に `tools = "core"` を書く。既存の設定にも次回の setup で 1 行足す。
5. studio: 起動ログの「LLM(Gemma 4 E4B)」をモデル名に。`--reasoning-format auto` は常に付ける(思考 OFF のサーバに要求ごとの思考を足しても content が崩れない)。

## 結論

1. **E4B(16GB RAM の PC)でも制作は通る**: 思考 ON + 18 ツール + 上の修正。確認の記録は 12B より粗い(4/8 対 8/8)が、本制作・やり直し・修正後の再確認まで届く。
2. **思考 ON は小さいモデルほど必須**。12B は思考 OFF だと一度もツールを呼ばない(26B の検証で見た「本文に書いて終わる」より重い)。公式の「思考で function calling の精度が上がる」のとおり。
3. **12B は 26B に近い**: 8/8 を記録し、エラー 0。ただし Q4_0 で 7.2GB なので、GPU が H3 で埋まっている間は CPU だけで動き RAM を 8GB 近く使う。RAM 16GB の PC では H3 の生成中に厳しいので、**VRAM 8GB 以上かつ RAM 24GB 以上**向けの選択肢(`[llm] model = "12b"`)。
4. **ツール数が決定的**: 43 個では E4B は本制作を始められない。18 個に絞ると始められる。公式・コミュニティの目安(10〜15 個)と一致。
5. **文脈 16384 は品質確認で足りなくなる**: 画像を何枚も見るので、予算で古い履歴を落としながら進む。VRAM に余裕があれば `[llm] ctx = 32768`。

## 次

- E4B の思考を「エージェントの要求だけ ON」にできるか(サーバは `--reasoning off`、要求に `chat_template_kwargs.enable_thinking = true`)。できれば studio の E4B 既定を変えずに済む(H3 の呼び出しに思考が混ざらない)。
- 台本の 3 ターン目(「create_music_video を呼んで」)は、2 ターン目で始まった後だと 2 本目を作らせてしまう(2c)。台本を直す。
- Windows(4060 8GB、RAM 16GB)で同じ台本を通し、CPU だけの E4B での 1 ターンの待ちを測る。
