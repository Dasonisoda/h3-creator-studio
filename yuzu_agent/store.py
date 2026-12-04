# Copyright 2026 YUZUKI. Licensed under the Apache License, Version 2.0.
# SPDX-License-Identifier: Apache-2.0
import json
import os
import sqlite3
import time
import uuid


def uid():
    return uuid.uuid4().hex


class Store:
    def __init__(self, directory):
        directory.mkdir(parents=True, exist_ok=True, mode=0o700)
        os.chmod(directory, 0o700)
        path = directory / "chat.sqlite3"
        self.db = sqlite3.connect(path)
        self.db.row_factory = sqlite3.Row
        os.chmod(path, 0o600)
        self.db.executescript("""
          CREATE TABLE IF NOT EXISTS chats(id TEXT PRIMARY KEY,title TEXT,status TEXT,created REAL);
          CREATE TABLE IF NOT EXISTS messages(seq INTEGER PRIMARY KEY AUTOINCREMENT,chat TEXT,data TEXT);
          CREATE TABLE IF NOT EXISTS events(seq INTEGER PRIMARY KEY AUTOINCREMENT,chat TEXT,kind TEXT,data TEXT);
          CREATE TABLE IF NOT EXISTS approvals(id TEXT PRIMARY KEY,chat TEXT,name TEXT,args TEXT,state TEXT);
          CREATE TABLE IF NOT EXISTS assets(id TEXT PRIMARY KEY,path TEXT,mime TEXT);
          CREATE TABLE IF NOT EXISTS attachments(id TEXT PRIMARY KEY,chat TEXT,data TEXT);
          CREATE TABLE IF NOT EXISTS reviews(id TEXT PRIMARY KEY,chat TEXT,data TEXT,state TEXT);
          CREATE TABLE IF NOT EXISTS productions(chat TEXT PRIMARY KEY,data TEXT);
          CREATE TABLE IF NOT EXISTS comparisons(chat TEXT,project TEXT,kind TEXT,idx INTEGER,data TEXT,PRIMARY KEY(chat,project,kind,idx));
          CREATE TABLE IF NOT EXISTS continuity_checks(chat TEXT,project TEXT,kind TEXT,idx INTEGER,verdict TEXT,data TEXT,PRIMARY KEY(chat,project,kind,idx));
          CREATE TABLE IF NOT EXISTS story_checks(chat TEXT,project TEXT,kind TEXT,requirement TEXT,verdict TEXT,data TEXT,PRIMARY KEY(chat,project,kind,requirement));
          CREATE TABLE IF NOT EXISTS local_exports(id TEXT PRIMARY KEY,chat TEXT,data TEXT);
          CREATE TABLE IF NOT EXISTS budgets(chat TEXT,project TEXT,kind TEXT,retries INTEGER,recoveries INTEGER,expires REAL,reserved INTEGER,
            PRIMARY KEY(chat,project,kind));
          CREATE TABLE IF NOT EXISTS scene_checks(chat TEXT,project TEXT,kind TEXT,idx INTEGER,
            evidence INTEGER,verdict TEXT,data TEXT,revision INTEGER DEFAULT 0,PRIMARY KEY(chat,project,kind,idx));
          CREATE TABLE IF NOT EXISTS watches(chat TEXT,type TEXT,id TEXT,kind TEXT,data TEXT,
            active INTEGER,PRIMARY KEY(chat,type,id,kind));
        """)
        # 2026-12-03: おまかせ(自動実行)モード。chats.auto = 1 の会話は承認カードを出さずに実行する。auto_runs は 1 時間あたりの生成開始の数を数える
        try:
            self.db.execute("ALTER TABLE chats ADD COLUMN auto INTEGER NOT NULL DEFAULT 0")
        except sqlite3.OperationalError:
            pass                                                   # 既に列がある
        self.db.execute("CREATE TABLE IF NOT EXISTS auto_runs(chat TEXT,name TEXT,at REAL)")
        try:
            self.db.execute("ALTER TABLE chats ADD COLUMN lang TEXT NOT NULL DEFAULT 'ja'")     # 返事の言語(画面の言語)
        except sqlite3.OperationalError:
            pass
        # 自動確認: auto = MV・ショートは確認、単発は LLM の目が信じられるときだけ / on = すべて / off = 自動では確認しない
        try:
            self.db.execute("ALTER TABLE chats ADD COLUMN review TEXT NOT NULL DEFAULT 'auto'")
        except sqlite3.OperationalError:
            pass
        self.db.commit()
        self.recover()

    def execute(self, query, params=()):
        cur = self.db.execute(query, params)
        self.db.commit()
        return cur

    def recover(self):
        for row in self.db.execute('SELECT id,data FROM local_exports').fetchall():
            data=json.loads(row['data'])
            if data.get('status') in ('running','queued'):
                data.update(status='failed',message='再起動で書き出しが中断されました。元動画を確認して再開してください。')
                self.execute('UPDATE local_exports SET data=? WHERE id=?',(json.dumps(data,ensure_ascii=False),row['id']))
        self.execute("UPDATE reviews SET state='interrupted' WHERE state='running'")
        self.execute("UPDATE approvals SET state='expired' WHERE state IN ('pending','executing')")
        for row in self.db.execute("SELECT id FROM chats WHERE status != 'idle'").fetchall():
            self.close_open_tools(row["id"])
            self.event(row["id"], "error", {"text": "再起動で会話処理が中断しました。Studio側の生成は継続している可能性があります。操作は再実行していません。"})
        self.execute("UPDATE chats SET status='idle'")

    def new_chat(self, auto=False):
        id_ = uid()
        self.execute("INSERT INTO chats(id,title,status,created,auto) VALUES (?,?,?,?,?)", (id_, "新しい会話", "idle", time.time(), 1 if auto else 0))
        return id_

    def set_auto(self, chat, enabled):
        """おまかせ(自動実行)の ON / OFF。画面の操作だけが呼ぶ(モデルのツールからは変えられない)。"""
        self.execute("UPDATE chats SET auto=? WHERE id=?", (1 if enabled else 0, chat))

    CHAT_TABLES = ("messages", "events", "approvals", "attachments", "reviews", "productions", "comparisons", "continuity_checks",
                   "story_checks", "local_exports", "budgets", "scene_checks", "watches", "auto_runs")

    def rename_chat(self, chat, title):
        self.execute("UPDATE chats SET title=? WHERE id=?", (title, chat))

    def delete_chat(self, chat):
        """会話を消す(履歴・制作メモ・判定・添付の記録・監視)。画像などの実体(Studio のギャラリー、assets の登録)は残す。"""
        for table in self.CHAT_TABLES:
            self.db.execute(f"DELETE FROM {table} WHERE chat=?", (chat,))
        self.db.execute("DELETE FROM chats WHERE id=?", (chat,))
        self.db.commit()

    def set_lang(self, chat, lang):
        self.execute("UPDATE chats SET lang=? WHERE id=?", ("en" if lang == "en" else "ja", chat))

    def lang(self, chat):
        row = self.db.execute("SELECT lang FROM chats WHERE id=?", (chat,)).fetchone()
        return "en" if row and row["lang"] == "en" else "ja"

    def set_review_mode(self, chat, mode):
        self.execute("UPDATE chats SET review=? WHERE id=?", (mode if mode in ("auto", "on", "off") else "auto", chat))

    def review_mode(self, chat):
        row = self.db.execute("SELECT review FROM chats WHERE id=?", (chat,)).fetchone()
        return row["review"] if row and row["review"] in ("auto", "on", "off") else "auto"

    def auto_enabled(self, chat):
        row = self.db.execute("SELECT auto FROM chats WHERE id=?", (chat,)).fetchone()
        return bool(row and row["auto"])

    def auto_runs(self, chat, since):
        return self.db.execute("SELECT COUNT(*) FROM auto_runs WHERE chat=? AND at>?", (chat, since)).fetchone()[0]

    def record_auto_run(self, chat, name):
        self.execute("INSERT INTO auto_runs VALUES (?,?,?)", (chat, name, time.time()))

    def chat(self, id_):
        row = self.db.execute("SELECT * FROM chats WHERE id=?", (id_,)).fetchone()
        return dict(row) if row else None

    def chats(self):
        return [dict(r) for r in self.db.execute("SELECT * FROM chats ORDER BY created DESC")]

    def status(self, chat, status):
        self.execute("UPDATE chats SET status=? WHERE id=?", (status, chat))

    def message(self, chat, data):
        self.execute("INSERT INTO messages(chat,data) VALUES (?,?)", (chat, json.dumps(data, ensure_ascii=False)))

    def messages(self, chat):
        return [json.loads(r[0]) for r in self.db.execute("SELECT data FROM messages WHERE chat=? ORDER BY seq", (chat,))]

    def close_open_tools(self, chat):
        messages = self.messages(chat)
        answered = {m.get("tool_call_id") for m in messages if m["role"] == "tool"}
        for m in messages:
            for call in m.get("tool_calls", []):
                if call["id"] not in answered:
                    self.message(chat, {"role": "tool", "tool_call_id": call["id"],
                        "content": "処理が中断されました。実行結果は未確認です。再発注せず状態を確認してください。"})

    def event(self, chat, kind, data):
        self.execute("INSERT INTO events(chat,kind,data) VALUES (?,?,?)",
                     (chat, kind, json.dumps(data, ensure_ascii=False)))

    def production(self, chat):
        row = self.db.execute('SELECT data FROM productions WHERE chat=?',(chat,)).fetchone()
        data = json.loads(row[0]) if row else {'aspect':'16:9','quality':'fast','style':'none','workflow':'trial_first',
            'stage':'planning','decisions':[],'avoid':[],'next_action':'素材と世界観から制作案をまとめる'}
        materials = {}
        for row in self.db.execute("SELECT data FROM events WHERE chat=? AND kind='user' ORDER BY seq",(chat,)):
            for a in json.loads(row[0]).get('attachments',[]):
                materials[a['media_id']] = {k:a.get(k) for k in ('media_id','kind','name','asset')}
        data['materials'] = list(materials.values())
        return data

    def save_production(self, chat, data):
        data = dict(data)
        data.pop('materials',None)
        self.execute('INSERT OR REPLACE INTO productions VALUES (?,?)',(chat,json.dumps(data,ensure_ascii=False)))

    def scene_evidence(self, chat, project, kind, index, evidence=False):
        self.execute('INSERT OR IGNORE INTO scene_checks(chat,project,kind,idx,evidence,verdict,data) VALUES (?,?,?,?,?,?,?)',
            (chat,project,kind,index,0,'unchecked','{}'))
        if evidence:
            self.execute('UPDATE scene_checks SET evidence=1 WHERE chat=? AND project=? AND kind=? AND idx=?',
                (chat,project,kind,index))

    def invalidate_scene(self, chat, project, kind, index):
        self.scene_evidence(chat,project,kind,index)
        self.execute("UPDATE scene_checks SET evidence=0,verdict='unchecked',data='{}',revision=revision+1 WHERE chat=? AND project=? AND kind=? AND idx=?",
            (chat,project,kind,index))
        self.execute("UPDATE continuity_checks SET verdict='unchecked',data='{}' WHERE chat=? AND project=? AND kind=? AND idx IN (?,?)",
            (chat,project,kind,index-1,index))
        self.execute("UPDATE story_checks SET verdict='unchecked',data='{}' WHERE chat=? AND project=? AND kind=?",(chat,project,kind))

    def snapshot(self, chat):
        result = self.chat(chat)
        if not result:
            return None
        result["events"] = [{"seq": r["seq"], "kind": r["kind"], **json.loads(r["data"])}
            for r in self.db.execute("SELECT * FROM events WHERE chat=? ORDER BY seq", (chat,))]
        result["approvals"] = [{**dict(r), "args": json.loads(r["args"])}
            for r in self.db.execute("SELECT * FROM approvals WHERE chat=? AND state='pending'", (chat,))]
        result["watches"] = [dict(r) | {"data": json.loads(r["data"])}
            for r in self.db.execute("SELECT * FROM watches WHERE chat=?", (chat,))]
        result['production'] = self.production(chat)
        result['comparisons'] = [json.loads(r[0]) for r in self.db.execute('SELECT data FROM comparisons WHERE chat=?',(chat,))]
        result['continuity_checks'] = [{**dict(r),'data':json.loads(r['data'])} for r in self.db.execute(
            'SELECT * FROM continuity_checks WHERE chat=? ORDER BY project,idx',(chat,))]
        result['story_checks'] = [{**dict(r),'data':json.loads(r['data'])} for r in self.db.execute(
            'SELECT * FROM story_checks WHERE chat=? ORDER BY project,requirement',(chat,))]
        result['budgets'] = [dict(r) for r in self.db.execute('SELECT * FROM budgets WHERE chat=? AND expires>?',(chat,time.time()))]
        result['scene_checks'] = [{**dict(r),'data':json.loads(r['data'])} for r in self.db.execute(
            'SELECT * FROM scene_checks WHERE chat=? ORDER BY project,idx',(chat,))]
        return result
