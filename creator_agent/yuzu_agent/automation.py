# Copyright 2026 YUZUKI. Licensed under the Apache License, Version 2.0.
# SPDX-License-Identifier: Apache-2.0
"""User-granted per-project budgets. Model tools cannot grant themselves permission."""
import json
import time


class Budgets:
    def __init__(self,store): self.store=store

    def grant(self,chat,project,kind,retries,recoveries):
        self.store.execute('INSERT OR REPLACE INTO budgets VALUES (?,?,?,?,?,?,?)',
            (chat,project,kind,retries,recoveries,time.time()+86400,0))

    def consume(self,chat,name,args):
        if name not in ('retry_scene','recover_project'):
            return False
        if name=='retry_scene' and args.get('render',True) is not True:
            return False
        project,kind=args.get('project_id'),args.get('kind','mv')
        column='retries' if name=='retry_scene' else 'recoveries'
        if name=='retry_scene':
            row=self.store.db.execute("SELECT evidence,verdict,data FROM scene_checks WHERE chat=? AND project=? AND kind=? AND idx=?",
                (chat,project,kind,args.get('index'))).fetchone()
            if not row or not row['evidence'] or row['verdict']!='revise': return False
            if json.loads(row['data'] or '{}').get('weak'): return False      # 小さい LLM の判定(参考)では、許可された回数でも自動で作り直さない
        cur=self.store.execute(f'UPDATE budgets SET {column}={column}-1 WHERE chat=? AND project=? AND kind=? AND {column}>0 AND expires>?',
            (chat,project,kind,time.time()))
        if cur.rowcount:
            self.store.event(chat,'notice',{'text':f'事前に許可された回数内で、{project} の'+('要修正シーンを再生成します。' if name=='retry_scene' else '失敗した制作の復旧を試みます。')})
            return True
        return False

    def revoke(self,chat,project,kind='mv'):
        self.store.execute('UPDATE budgets SET retries=0,recoveries=0 WHERE chat=? AND project=? AND kind=?',(chat,project,kind))
