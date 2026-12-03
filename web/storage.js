// Copyright 2026 YUZUKI. Licensed under the Apache License, Version 2.0.
// SPDX-License-Identifier: Apache-2.0
// 重みの置き場所(外付け SSD の「倉庫」と、内蔵 SSD の「作業場」。設計は docs/STORAGE.md)。エンジンの欄(web/app.js)が使う。
// GET /api/storage の答えを覚える。読むのは、/api/status が置き場所を使っていると示すとき(エンジンに storage がある)か、外付けを使っているとき、
// エンジンの欄を開いているときだけで、10 秒おき。内蔵への入れ直しの間は 2 秒おき(進み具合 progress_text を出す)。
// 「もう一度確かめる」は POST /api/storage/check、「ローカルに入れ直す」は確認のあと POST /api/storage/relocalize {component, confirm: true}。
// 文の組み立て(rowView・lineView・summary・confirmText)は DOM に触れない。描くのは app.js。
const STORAGE = (() => {
  const SLOW_MS = 10000;                // ふだんの読み直しの間隔
  const FAST_MS = 2000;                 // 内蔵への入れ直しの間
  const subs = [];
  let inflight = null;

  const S = {
    info: null,                         // GET /api/storage の答え(読めていなければ null)
    at: 0,                              // 最後に読み始めた時刻(ミリ秒)
    unsupported: false,                 // /api/storage が無い(古い管理役): 以後は読まない
    checking: false,                    // 「もう一度確かめる」の最中
    actError: null,                     // 確かめる・入れ直すが断られた理由 {component, error}(押した行に、次に押すまで出す)
  };

  const errText = (e) => String((e && e.message) || e);
  const valid = (x) => !!x && typeof x === "object" && (x.mode === "local" || x.mode === "external");
  // GB の数: 10 以上は整数、それ未満は小数 1 桁(数でなければ "?")
  const gb = (v) => { const n = Number(v); return v == null || !isFinite(n) ? "?" : n >= 10 ? String(Math.round(n)) : String(Math.round(n * 10) / 10); };
  S.gb = gb;

  async function call(url, method, body) {
    const r = await fetch(url, { method: method || "GET", headers: langHeaders(body ? { "Content-Type": "application/json" } : undefined), body: body ? JSON.stringify(body) : undefined });
    const js = await r.json().catch(() => ({}));
    if (!r.ok) {
      const e = new Error(typeof js.detail === "string" ? js.detail : t("通信に失敗しました({status})", { status: r.status }));
      e.status = r.status;
      throw e;
    }
    return js;
  }

  // 変わったら呼ぶもの。fn(finished): finished は「確かめ終わった・入れ直しが終わった」(/api/status も読み直すとき)
  S.onChange = (fn) => { subs.push(fn); return () => { const i = subs.indexOf(fn); if (i >= 0) subs.splice(i, 1); }; };
  const notify = (finished) => subs.slice().forEach((fn) => { try { fn(!!finished); } catch (e) { console.error(e); } });

  // 答えを覚える。入れ直しが終わった(relocalizing が消えた)なら true
  function set(x) {
    if (!valid(x)) return false;
    const was = S.info && S.info.relocalizing;
    S.info = x;
    return !!was && !x.relocalizing;
  }

  // /api/status が置き場所を使っていると示すか(エンジンか同梱 LLM に storage がある)
  S.used = (status) => !!status && (Object.values(status.components || {}).some((c) => !!(c && c.storage)) || !!(status.llm && status.llm.storage));

  // 次に /api/storage を読むまでの間隔(ミリ秒)。null なら読まない
  S.gap = (status, panelOpen) => {
    if (S.unsupported) return null;
    const info = S.info;
    if (info && info.relocalizing) return FAST_MS;
    if (S.used(status) || (info && info.mode === "external") || panelOpen) return SLOW_MS;
    return null;
  };

  // poll(/api/status)のたびに呼ぶ。読む時なら読み始めて、その Promise を返す(読まなければ null)
  S.tick = (status, panelOpen) => {
    const gap = S.gap(status, panelOpen);
    if (gap == null || inflight || Date.now() - S.at < gap) return null;
    return S.load();
  };

  // 読む。読んでいる最中に呼ばれたら、その読みを待つ(重ねて読まない)
  S.load = () => {
    if (inflight) return inflight;
    S.at = Date.now();
    inflight = (async () => {
      let finished = false;
      try { finished = set(await call("/api/storage")); } catch (e) { if (e.status === 404) S.unsupported = true; }
      inflight = null;
      notify(finished);
    })();
    return inflight;
  };

  // 「もう一度確かめる」(つなぎ直したあと)。目印を読み直して、/api/status も読み直させる
  S.check = async (name) => {
    S.checking = true;
    S.actError = null;
    notify(false);
    try { set(await call("/api/storage/check", "POST")); S.at = Date.now(); } catch (e) { S.actError = { component: name || null, error: errText(e) }; }
    S.checking = false;
    notify(true);
  };

  // 外付けに無い(つながっていない)エンジンの記録 {component, label, size_gb}
  S.missingEntry = (name) => ((S.info && S.info.missing) || []).find((m) => m && m.component === name) || null;

  // 「ローカルに入れ直す」の確認の文。label はエンジンの名前(missing に label があればそれ)
  S.confirmText = (name, label) => {
    const m = S.missingEntry(name);
    const lab = (m && m.label) || label || name;
    return m && m.size_gb != null
      ? t("{label} の重み 約 {size}GB を内蔵の SSD に取り直します。回線次第で長くかかります。よろしいですか?", { label: lab, size: gb(m.size_gb) })
      : t("{label} の重みを内蔵の SSD に取り直します。回線次第で長くかかります。よろしいですか?", { label: lab });
  };

  // 「ローカルに入れ直す」: 大きさを知るために読み直してから確かめ、はいなら送る(setup --only <エンジン> --storage local を裏で走らせる)。送ったら true
  S.relocalize = async (name, label) => {
    if (!S.missingEntry(name)) await S.load();
    if (!confirm(S.confirmText(name, label))) return false;
    S.actError = null;
    let ok = true;
    try { set(await call("/api/storage/relocalize", "POST", { component: name, confirm: true })); S.at = Date.now(); }
    catch (e) { S.actError = { component: name, error: errText(e) }; ok = false; }      // 400 / 409(別の入れ直しが走っているなど)
    notify(false);
    return ok;
  };

  // エンジンの行の置き場所の欄。st は /api/status の components.<name>.storage(無ければ undefined)。
  // 戻り: null(出さない)か {kind: "missing" | "staging" | "relocalizing" | "error", text, buttons(確かめる・入れ直すを出すか), err}
  S.rowView = (name, st) => {
    const info = S.info;
    const err = S.actError && S.actError.component === name ? S.actError.error : "";
    if (info && info.relocalizing === name)
      return { kind: "relocalizing", text: t("内蔵の SSD に入れ直しています…") + (info.progress_text ? " " + info.progress_text : ""), buttons: false, err };
    const missing = st ? st.state === "missing" : !!S.missingEntry(name);      // /api/status の方が新しい(2 秒おき)
    if (missing) return { kind: "missing", text: (st && st.message) || t("外付けの SSD({dir})がつながっていません", { dir: (info && info.external_dir) || "" }), buttons: true, err };
    if (st && st.state === "staging") return { kind: "staging", text: st.message || t("外付けから内蔵へ写しています"), buttons: false, err };
    return err ? { kind: "error", text: "", buttons: false, err } : null;
  };

  // 外付けに無くて使えないエンジンの名前(/api/status の storage と、/api/storage の missing を合わせる。status が ok と言うものは除く)
  S.missingLabels = (status) => {
    const comps = (status && status.components) || {};
    const st = (name) => (name === "llm" ? status && status.llm && status.llm.storage : comps[name] && comps[name].storage);
    const label = (name) => (name === "llm" ? t("同梱 LLM") : (comps[name] && comps[name].label) || name);
    const out = [];
    const add = (name, lab) => { if (!out.some((x) => x.name === name)) out.push({ name, label: lab }); };
    for (const [name, c] of Object.entries(comps)) if (c && c.storage && c.storage.state === "missing") add(name, c.label || name);
    if (status && status.llm && status.llm.storage && status.llm.storage.state === "missing") add("llm", label("llm"));
    for (const m of (S.info && S.info.missing) || []) {
      const s = m && st(m.component);
      if (m && !(s && s.state !== "missing")) add(m.component, m.label || label(m.component));
    }
    return out;
  };

  // 畳んだエンジンの欄の見出しに足す 1 行。null なら足さない。error は見出しを赤くする(欄が自動で開く)
  S.summary = (status) => {
    const info = S.info;
    if (info && info.relocalizing) {
      const m = S.missingEntry(info.relocalizing), c = status && status.components && status.components[info.relocalizing];
      const label = (m && m.label) || (c && c.label) || (info.relocalizing === "llm" ? t("同梱 LLM") : info.relocalizing);
      return { text: t("{label} を内蔵の SSD に入れ直しています…", { label }) + (info.progress_text ? " " + info.progress_text : ""), error: false };
    }
    const names = S.missingLabels(status).map((x) => x.label);
    if (names.length) return { text: t("外付けの SSD がつながっていません(使えないエンジン: {names})", { names: names.join(t("、")) }), error: true };
    if (info && info.mode === "external" && info.connected === false) return { text: t("外付けの SSD がつながっていません"), error: false };
    return null;
  };

  // エンジンの欄の上の 1 行(外付けを使っているときだけ)。null なら出さない。
  // 戻り: {text, external, connected, title(作業場の写しの一覧), error}
  S.lineView = () => {
    const info = S.info;
    if (!info || (info.mode !== "external" && !info.error)) return null;
    const external = info.mode === "external";
    const dir = info.external_dir || "";
    const limit = Number(info.hot_limit_gb);
    const text = !external ? "" : info.hot_limit_gb != null && isFinite(limit) && limit > 0
      ? t("重みの置き場所: 外付け {dir}(作業場 {used}/{limit}GB)", { dir, used: gb(info.hot_used_gb || 0), limit: gb(limit) })
      : t("重みの置き場所: 外付け {dir}(作業場 {used}GB)", { dir, used: gb(info.hot_used_gb || 0) });
    const staged = (info.staged || []).filter((x) => x && x.name).map((x) => `${x.name} ${gb(x.size_gb)}GB`);
    const title = staged.length ? t("作業場(内蔵の {dir})の写し: {list}", { dir: info.hot_dir || "", list: staged.join(", ") })
      : t("作業場(内蔵の {dir})には、まだ写しがありません", { dir: info.hot_dir || "" });
    return { text, external, connected: info.connected !== false, title, error: info.error ? String(info.error) : "" };
  };

  return S;
})();
