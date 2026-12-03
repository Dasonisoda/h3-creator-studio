# Copyright 2026 YUZUKI. Licensed under the Apache License, Version 2.0.
# SPDX-License-Identifier: Apache-2.0
"""重みの置き場所(外付け SSD。web/storage.js の STORAGE と、web/app.js のエンジンの欄)の画面の整合:
置き場所の 1 行の要素がエンジンの欄にある、storage.js が app.js より先に読まれる、使う API が契約どおり(docs/STORAGE.md の 5. API)、
app.js がエンジンの行・同梱 LLM の行・畳んだ見出し・poll につないでいる。node があれば、偽の環境で storage.js を読み込み、
読む間隔・1 行の文・行の欄(つながっていない・写している・入れ直している)・見出しの文・確かめる・入れ直す(確認してから)を確かめる。
説明書(docs/USAGE.md・USAGE.en.md)と README に、外付け SSD の節と setup のオプションがあることも見る。"""
import re
import shutil
import subprocess
import unittest

from studio.config import REPO_ROOT

WEB = REPO_ROOT / "web"

# 偽の環境で i18n.js と storage.js を読み、STORAGE を確かめる(assert が外れたら exit 1)。fetch は呼ばれた URL・本文を覚えて、answers[url] を返す
NODE_HARNESS = r"""
const fs = require("fs"), vm = require("vm"), assert = require("assert"), path = require("path");
const dir = process.argv[process.argv.length - 1];
const src = fs.readFileSync(path.join(dir, "i18n.js"), "utf8") + "\n" + fs.readFileSync(path.join(dir, "storage.js"), "utf8");
const J = (x) => (x === undefined ? x : JSON.parse(JSON.stringify(x)));       // 別の realm のオブジェクトを素の形にする
function load(lang) {
  const env = { calls: [], answers: {}, confirmed: true, confirms: [], now: 1000000, finished: [] };
  const ctx = {
    localStorage: { getItem: (k) => (k === "yuzu.lang" ? lang : null), setItem() {} }, navigator: { language: lang }, console,
    fetch: async (url, opt) => {
      env.calls.push([opt.method, url, opt.body ? JSON.parse(opt.body) : undefined, opt.headers["Accept-Language"]]);
      const a = env.answers[url];
      if (a instanceof Error) throw a;
      const [status, body] = a || [404, { detail: "Not Found" }];
      return { ok: status < 400, status, json: async () => J(body) };
    },
    confirm: (msg) => { env.confirms.push(msg); return env.confirmed; },
    Date: { now: () => env.now },
  };
  vm.createContext(ctx);
  env.S = vm.runInContext(src + "\n;STORAGE", ctx);
  env.S.onChange((f) => env.finished.push(f));
  return env;
}

const DIR = "/media/u/ssd/yuzu-models";
const EXT = { mode: "external", external_dir: DIR, connected: true, hot_dir: "/home/u/studio/components/.hot", hot_limit_gb: 44, hot_used_gb: 36.62,
  staged: [{ component: "h3", name: "transformer_int8", size_gb: 32.1, last_used: 1 }, { component: "h3", name: "vae_decoder_fp16", size_gb: 4.6, last_used: 1 }],
  missing: [], relocalizing: null, progress_text: "", error: "" };
const GONE = { ...EXT, connected: false, missing: [{ component: "ace", label: "音楽(ACE-Step)", size_gb: 15.4 }, { component: "llm", label: "同梱 LLM", size_gb: 5.6 }] };
const LOCAL = { mode: "local", external_dir: "", connected: false, hot_dir: "", hot_limit_gb: null, hot_used_gb: 0, staged: [], missing: [], relocalizing: null, progress_text: "", error: "" };
const MSG = `外付けの SSD(${DIR})がつながっていません`;
const status = (comps, llm) => ({ components: comps, llm: llm || { state: "stopped" } });
const plain = status({ h3: { label: "動画(MiniMax-H3)", state: "stopped" }, ace: { label: "音楽(ACE-Step)", state: "stopped" } });
const used = status({ h3: { label: "動画(MiniMax-H3)", state: "ready", storage: { state: "ok", message: "" } },
  ace: { label: "音楽(ACE-Step)", state: "stopped", storage: { state: "missing", message: MSG } } });

(async () => {
  let env = load("ja");
  const S = env.S;

  // 置き場所を使っているか(/api/status のエンジンか同梱 LLM に storage がある)
  assert.strictEqual(S.used(plain), false);
  assert.strictEqual(S.used(used), true);
  assert.strictEqual(S.used(status({}, { state: "stopped", storage: { state: "ok" } })), true);
  assert.strictEqual(S.used(null), false);

  // 読む間隔: 使っていなくて欄を閉じていれば読まない。使っている・外付け・欄を開いている間は 10 秒、入れ直しの間は 2 秒
  assert.strictEqual(S.gap(plain, false), null);
  assert.strictEqual(S.gap(plain, true), 10000);
  assert.strictEqual(S.gap(used, false), 10000);
  S.info = J(LOCAL);
  assert.strictEqual(S.gap(plain, false), null);
  S.info = J(EXT);
  assert.strictEqual(S.gap(plain, false), 10000);
  S.info = { ...J(GONE), relocalizing: "ace" };
  assert.strictEqual(S.gap(plain, false), 2000);
  S.info = null;

  // tick: 間隔が来るまでは読まない。読んでいる最中も重ねて読まない
  env.answers["/api/storage"] = [200, EXT];
  const p = S.tick(used, false);
  assert.ok(p);
  assert.strictEqual(S.tick(used, false), null);
  await p;
  assert.deepStrictEqual(env.calls, [["GET", "/api/storage", undefined, "ja"]]);
  assert.deepStrictEqual(J(S.info), EXT);
  assert.deepStrictEqual(env.finished, [false]);
  env.now += 9999;
  assert.strictEqual(S.tick(used, false), null);
  env.now += 1;
  await S.tick(used, false);
  assert.strictEqual(env.calls.length, 2);
  env.answers["/api/storage"] = [200, { detail: "x" }];         // 形の違う答えは覚えない
  await S.load();
  assert.deepStrictEqual(J(S.info), EXT);

  // 置き場所の 1 行(外付けのときだけ)。作業場の数は 10GB 以上を整数に。写しの一覧は title
  let v = J(S.lineView());
  assert.strictEqual(v.text, `重みの置き場所: 外付け ${DIR}(作業場 37/44GB)`);
  assert.deepStrictEqual([v.external, v.connected, v.error], [true, true, ""]);
  assert.strictEqual(v.title, "作業場(内蔵の /home/u/studio/components/.hot)の写し: transformer_int8 32GB, vae_decoder_fp16 4.6GB");
  S.info = { ...J(EXT), hot_limit_gb: null, hot_used_gb: 0, staged: [] };
  v = J(S.lineView());
  assert.strictEqual(v.text, `重みの置き場所: 外付け ${DIR}(作業場 0GB)`);
  assert.strictEqual(v.title, "作業場(内蔵の /home/u/studio/components/.hot)には、まだ写しがありません");
  S.info = J(GONE);
  assert.strictEqual(S.lineView().connected, false);
  S.info = J(LOCAL);
  assert.strictEqual(S.lineView(), null);                        // 内蔵だけ(今までどおり)なら出さない
  S.info = { ...J(LOCAL), error: "入れ直しに失敗しました" };
  assert.deepStrictEqual([S.lineView().external, S.lineView().error], [false, "入れ直しに失敗しました"]);
  S.info = null;
  assert.strictEqual(S.lineView(), null);

  // エンジンの行の欄: /api/status の storage が新しい(ok なら、/api/storage の missing にあっても出さない)
  S.info = J(GONE);
  assert.strictEqual(S.rowView("h3", { state: "ok", message: "" }), null);
  assert.strictEqual(S.rowView("ace", { state: "ok", message: "" }), null);
  let r = J(S.rowView("ace", { state: "missing", message: MSG }));
  assert.deepStrictEqual([r.kind, r.text, r.buttons, r.err], ["missing", MSG, true, ""]);
  r = J(S.rowView("llm", undefined));                             // status に storage が無ければ /api/storage の missing。文は画面で組み立てる
  assert.deepStrictEqual([r.kind, r.text, r.buttons], ["missing", MSG, true]);
  assert.strictEqual(S.rowView("h3image", undefined), null);
  r = J(S.rowView("h3image", { state: "staging", message: "外付けから内蔵へ写しています 12/32GB(残り 約 25 秒)" }));
  assert.deepStrictEqual([r.kind, r.text, r.buttons], ["staging", "外付けから内蔵へ写しています 12/32GB(残り 約 25 秒)", false]);
  S.info = { ...J(GONE), relocalizing: "ace", progress_text: "3/15GB" };
  r = J(S.rowView("ace", { state: "missing", message: MSG }));
  assert.deepStrictEqual([r.kind, r.text, r.buttons], ["relocalizing", "内蔵の SSD に入れ直しています… 3/15GB", false]);

  // 畳んだ見出しの文: 使えないエンジンがあれば赤く(欄が開く)。つながっていないだけ(全部写しで動く)なら赤くしない
  S.info = J(EXT);
  assert.strictEqual(S.summary(status({ h3: used.components.h3 })), null);
  S.info = J(GONE);
  let sm = J(S.summary(used));
  assert.deepStrictEqual(sm, { text: "外付けの SSD がつながっていません(使えないエンジン: 音楽(ACE-Step)、同梱 LLM)", error: true });
  sm = J(S.summary(status({ ace: { label: "音楽(ACE-Step)", state: "stopped", storage: { state: "ok" } } }, { state: "stopped", storage: { state: "ok" } })));
  assert.deepStrictEqual(sm, { text: "外付けの SSD がつながっていません", error: false });
  S.info = { ...J(GONE), relocalizing: "ace", progress_text: "3/15GB" };
  assert.deepStrictEqual(J(S.summary(used)), { text: "音楽(ACE-Step) を内蔵の SSD に入れ直しています… 3/15GB", error: false });
  assert.deepStrictEqual(J(S.missingLabels(used).map((x) => x.name)), ["ace", "llm"]);

  // もう一度確かめる: POST /api/storage/check。答えを覚えて、/api/status も読み直させる(finished = true)。断られたら押した行に理由
  env = load("ja");
  env.S.info = J(GONE);
  env.answers["/api/storage/check"] = [200, EXT];
  await env.S.check("ace");
  assert.deepStrictEqual(env.calls, [["POST", "/api/storage/check", undefined, "ja"]]);
  assert.deepStrictEqual(J(env.S.info), EXT);
  assert.deepStrictEqual(env.finished, [false, true]);
  assert.strictEqual(env.S.checking, false);
  env.answers["/api/storage/check"] = [500, { detail: "目印が読めません" }];
  await env.S.check("ace");
  assert.deepStrictEqual(J(env.S.actError), { component: "ace", error: "目印が読めません" });
  assert.strictEqual(env.S.rowView("ace", { state: "missing", message: MSG }).err, "目印が読めません");
  assert.strictEqual(env.S.rowView("h3", { state: "missing", message: MSG }).err, "");
  env.answers["/api/storage/check"] = [503, "<html>"];
  await env.S.check("ace");
  assert.strictEqual(env.S.actError.error, "通信に失敗しました(503)");

  // ローカルに入れ直す: 大きさつきで確かめ、断れば送らない。はいなら {component, confirm: true}。入れ直しの間は 2 秒おきに読む
  env = load("ja");
  env.S.info = J(GONE);
  env.confirmed = false;
  assert.strictEqual(await env.S.relocalize("ace", "ACE"), false);
  assert.deepStrictEqual(env.calls, []);
  assert.deepStrictEqual(env.confirms, ["音楽(ACE-Step) の重み 約 15GB を内蔵の SSD に取り直します。回線次第で長くかかります。よろしいですか?"]);
  env.confirmed = true;
  env.answers["/api/storage/relocalize"] = [202, { ...GONE, relocalizing: "ace", progress_text: "" }];
  assert.strictEqual(await env.S.relocalize("ace", "ACE"), true);
  assert.deepStrictEqual(env.calls, [["POST", "/api/storage/relocalize", { component: "ace", confirm: true }, "ja"]]);
  assert.strictEqual(env.S.info.relocalizing, "ace");
  assert.strictEqual(env.S.gap(used, false), 2000);
  env.answers["/api/storage"] = [200, { ...GONE, relocalizing: "ace", progress_text: "5/15GB" }];
  env.finished.length = 0;
  await env.S.load();
  assert.deepStrictEqual(env.finished, [false]);
  env.answers["/api/storage"] = [200, { ...GONE, missing: GONE.missing.slice(1) }];      // 終わった: /api/status も読み直させる
  await env.S.load();
  assert.deepStrictEqual(env.finished, [false, true]);
  assert.strictEqual(env.S.gap(plain, false), 10000);
  // 断られた(409 など): 押した行に理由。missing に無いエンジンは、先に読み直して大きさを探す(無ければ大きさ抜きの文)
  env.calls.length = 0;
  env.confirms.length = 0;
  env.answers["/api/storage"] = [200, EXT];
  env.answers["/api/storage/relocalize"] = [409, { detail: "入れ直しが走っています" }];
  assert.strictEqual(await env.S.relocalize("h3", "動画(MiniMax-H3)"), false);
  assert.deepStrictEqual(env.calls.map((c) => c[1]), ["/api/storage", "/api/storage/relocalize"]);
  assert.deepStrictEqual(env.confirms, ["動画(MiniMax-H3) の重みを内蔵の SSD に取り直します。回線次第で長くかかります。よろしいですか?"]);
  assert.deepStrictEqual(J(env.S.actError), { component: "h3", error: "入れ直しが走っています" });

  // /api/storage が無い管理役(404): 以後は読まない
  env = load("ja");
  await env.S.load();
  assert.strictEqual(env.S.unsupported, true);
  assert.strictEqual(env.S.gap(used, true), null);
  assert.strictEqual(env.S.tick(used, true), null);
  assert.strictEqual(env.calls.length, 1);

  // English
  env = load("en");
  env.S.info = J(GONE);
  assert.strictEqual(env.S.lineView().text, `Model weights: external ${DIR} (work area 37/44GB)`);
  assert.strictEqual(env.S.confirmText("llm", "x"), "Download the 同梱 LLM weights (about 5.6GB) again onto the internal SSD? This can take a long time depending on your connection.");
  assert.strictEqual(env.S.rowView("llm", undefined).text, `The external SSD (${DIR}) is not connected`);
  assert.strictEqual(env.S.summary(status({})).text, "The external SSD is not connected (engines unavailable: 音楽(ACE-Step), 同梱 LLM)");      // 名前はサーバの label のまま
  console.log("ok");
})().catch((e) => { console.error(e); process.exit(1); });
"""

STORAGE_IDS = ("storage", "storage-text", "storage-conn", "storage-err")


class StoragePageTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.html = (WEB / "index.html").read_text(encoding="utf-8")
        cls.ids = set(re.findall(r'id="([^"]+)"', cls.html))
        cls.app = (WEB / "app.js").read_text(encoding="utf-8")
        cls.js = (WEB / "storage.js").read_text(encoding="utf-8")

    def test_the_storage_line_is_in_the_engine_panel(self):
        body = self.html[self.html.index('id="parts-body"'):self.html.index('id="opline"')]
        for i in STORAGE_IDS:
            self.assertIn(f'id="{i}"', body)
        self.assertLess(body.index('id="storage"'), body.index('id="rows"'))        # エンジンの行の上
        self.assertRegex(body, r'<div id="storage"[^>]* hidden>')                  # 外付けを使っていなければ出さない

    def test_storage_js_is_loaded_after_i18n_and_before_app(self):
        order = re.findall(r'<script src="([\w.]+)"></script>', self.html)
        self.assertEqual(order[0], "i18n.js")
        self.assertLess(order.index("storage.js"), order.index("app.js"))

    def test_every_id_app_js_uses_is_in_the_page(self):
        used = set(re.findall(r'\$\("([\w-]+)"\)', self.app))
        self.assertEqual(sorted(u for u in used if u not in self.ids), [])
        for i in STORAGE_IDS:
            self.assertIn(i, used)

    def test_it_calls_the_storage_api_as_specified(self):
        """GET /api/storage、POST /api/storage/check、POST /api/storage/relocalize {component, confirm: true}(docs/STORAGE.md の 5. API)。
        API を呼ぶのは storage.js だけ。"""
        self.assertIn('call("/api/storage")', self.js)
        self.assertIn('call("/api/storage/check", "POST")', self.js)
        self.assertIn('call("/api/storage/relocalize", "POST", { component: name, confirm: true })', self.js)
        self.assertIn("if (!confirm(S.confirmText(name, label))) return false;", self.js)      # 入れ直しは確かめてから
        self.assertEqual(re.findall(r'["`](/api/storage[^"`]*)["`]', self.app), [])

    def test_app_js_wires_the_rows_the_summary_and_the_poll(self):
        a = self.app
        self.assertIn('store: buildStoreBox(name)', a)                          # エンジンの行
        self.assertIn('store: buildStoreBox("llm")', a)                         # 同梱 LLM の行
        self.assertIn("STORAGE.rowView(name, c.storage)", a)
        self.assertIn('STORAGE.rowView("llm", s.llm.storage)', a)
        self.assertIn("sb.bCheck.onclick = () => STORAGE.check(name);", a)
        self.assertIn("sb.bLocal.onclick = () => STORAGE.relocalize(name, sb.label || name);", a)
        self.assertIn('t("もう一度確かめる")', a)
        self.assertIn('t("ローカルに入れ直す")', a)
        summ = a[a.index("function summarize"):]
        summ = summ[:summ.index("\n}\n")]
        self.assertIn("STORAGE.summary(s)", summ)                               # 畳んだ見出しにも出す
        self.assertIn("!!(store && store.error)", summ)
        poll = a[a.index("async function poll"):]
        self.assertIn("STORAGE.tick(s, !partsCollapsed);", poll[:poll.index("\n}\n")])
        self.assertIn("if (finished) poll();", a)                               # 確かめた・入れ直したら /api/status を読み直す

    @unittest.skipUnless(shutil.which("node"), "node が無い")
    def test_scripts_parse(self):
        for f in ("storage.js", "app.js", "i18n.js"):
            r = subprocess.run(["node", "--check", str(WEB / f)], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, f + ": " + r.stderr)

    @unittest.skipUnless(shutil.which("node"), "node が無い")
    def test_storage_logic(self):
        r = subprocess.run(["node", "-e", NODE_HARNESS, str(WEB)], capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.strip(), "ok")


class StorageDocsTest(unittest.TestCase):
    def test_usage_has_the_section_in_both_languages(self):
        ja = (REPO_ROOT / "docs" / "USAGE.md").read_text(encoding="utf-8")
        en = (REPO_ROOT / "docs" / "USAGE.en.md").read_text(encoding="utf-8")
        self.assertIn("\n## 重みを外付け SSD に置く\n", ja)
        self.assertIn("(#重みを外付け-ssd-に置く)", ja)
        self.assertIn("\n## Keeping model weights on an external SSD\n", en)
        self.assertIn("(#keeping-model-weights-on-an-external-ssd)", en)
        for doc in (ja, en):
            for part in ("--storage", "--refresh-storage", "hot_limit_gb", "external_dir", "hot_dir", "exFAT", "STORAGE.md"):
                self.assertIn(part, doc)

    def test_readme_lists_the_setup_options(self):
        for name in ("README.md", "README.en.md"):
            doc = (REPO_ROOT / name).read_text(encoding="utf-8")
            self.assertRegex(doc, r"\n\| `--storage <[^`]+>` ", name)
            self.assertIn("--refresh-storage", doc)


if __name__ == "__main__":
    unittest.main()
