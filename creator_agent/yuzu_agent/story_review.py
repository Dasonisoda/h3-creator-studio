# Copyright 2026 YUZUKI. Licensed under the Apache License, Version 2.0.
# SPDX-License-Identifier: Apache-2.0
"""Ground each user requirement in inspected scenes, not in generated scripts."""
import json
from urllib.parse import quote


async def record(production, chat, args):
    kind=args.get('kind','mv')
    project=await production.http('GET',f'/api/{kind}/{quote(args["project_id"],safe="")}')
    actual={s['index'] for s in project.get('scenes',[])}
    selected=set(args['scene_indices'])
    if not selected<=actual:
        raise ValueError('存在しないシーン番号は根拠にできません。')
    rows=production.store.db.execute('SELECT idx,evidence FROM scene_checks WHERE chat=? AND project=? AND kind=?',
        (chat,args['project_id'],kind)).fetchall()
    seen={r['idx'] for r in rows if r['evidence']}
    if not selected<=seen:
        raise ValueError('根拠にするシーンの最新フレームを先に確認してください。')
    if args['verdict']=='confirmed' and not selected:
        raise ValueError('確認できた要件には根拠シーンが必要です。')
    if args['verdict']=='not_observed':
        if project.get('state')!='completed' or not actual or not actual<=seen:
            raise ValueError('未完成・未確認シーンがあるため不足と断定できません。判定保留にしてください。')
    data={**args,'kind':kind,'unseen_scene_indices':sorted(actual-seen),
        'scope':'抜き出しフレーム内での要件照合。not_observedはフレームで確認できないという意味で、動画中に存在しない証明ではありません。'
                '物語の因果関係、連続動作、台詞・歌詞・音声は未判定。要件リスト自体の完全性も保証しません。'}
    production.store.execute('INSERT OR REPLACE INTO story_checks VALUES (?,?,?,?,?,?)',
        (chat,args['project_id'],kind,args['requirement'].strip(),args['verdict'],json.dumps(data,ensure_ascii=False)))
    return {'saved':True,**data}
