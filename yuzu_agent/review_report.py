# Copyright 2026 YUZUKI. Licensed under the Apache License, Version 2.0.
# SPDX-License-Identifier: Apache-2.0
"""Summarize persisted checks, refreshing scene versions before using verdicts."""
import hashlib
import json
import time
from pathlib import Path
from .store import uid


def scene_version(scene, outputs):
    signature={k:scene.get(k) for k in ('clip_file','status','start','end')}
    if scene.get('clip_file'):
        path=Path(scene['clip_file']).resolve()
        if path.is_relative_to(outputs) and path.is_file():
            stat=path.stat();signature['file_version']=[stat.st_mtime_ns,stat.st_size]
    return hashlib.sha256(json.dumps(signature,sort_keys=True).encode()).hexdigest()


async def report(production,chat,args):
    kind=args.get('kind','mv');pid=args['project_id']
    raw=await production.mcp.call('get_project',{'project_id':pid,'kind':kind})
    if raw.get('isError'):raise ValueError('最新の制作状態を取得できないため集計しません。')
    project=json.loads(next(c['text'] for c in raw['content'] if c['type']=='text'))
    scenes=project.get('scenes',[])
    memo=production.store.production(chat);versions=memo.setdefault('scene_versions',{})
    for scene in scenes:
        key=f'{kind}:{pid}:{scene["index"]}'
        version=scene_version(scene,(production.config.studio_root/'outputs').resolve())
        # A verdict without a known source version is not safe to reuse either.
        if versions.get(key)!=version:
            production.store.invalidate_scene(chat,pid,kind,scene['index'])
        versions[key]=version
    production.store.save_production(chat,memo)
    snapshot=production.store.snapshot(chat)
    def filtered(key):return [x for x in snapshot[key] if x['project']==pid and x['kind']==kind]
    checks={x['idx']:x for x in filtered('scene_checks')}
    boundaries={x['idx']:x for x in filtered('continuity_checks')}
    indices=sorted(s['index'] for s in scenes)
    scene_rows=[{'index':i,'verdict':checks.get(i,{}).get('verdict','unchecked'),
                 'details':checks.get(i,{}).get('data',{})} for i in indices]
    pair_rows=[{'from':a,'to':b,'verdict':boundaries.get(a,{}).get('verdict','unchecked'),
                'details':boundaries.get(a,{}).get('data',{})} for a,b in zip(indices,indices[1:])]
    stories=filtered('story_checks')
    steps=[]
    unchecked=[x['index'] for x in scene_rows if x['verdict']=='unchecked']
    for offset in range(0,len(unchecked),4):
        steps.append({'tool':'preview_scenes','args':{'project_id':pid,'kind':kind,'scenes':unchecked[offset:offset+4],'frames':4},
            'purpose':'未確認シーンを確認しrecord_scene_checkへ保存。確認済みの合格シーンは再生成しない。'})
    pending=[x['from'] for x in pair_rows if x['verdict']=='unchecked']
    while pending:
        start=pending[0]
        steps.append({'tool':'preview_continuity','args':{'project_id':pid,'kind':kind,'index':start,'count':4},
            'purpose':'未確認の隣接ペアだけrecord_continuity_checkへ保存。'})
        pending=[i for i in pending if i>=start+3]
    return {'project_id':pid,'kind':kind,'project_state':project.get('state'),
        'scene_checks':scene_rows,'continuity_checks':pair_rows,'story_checks':stories,
        'attention':{'scenes':[x for x in scene_rows if x['verdict']!='pass' or x['details'].get('weak')],
                     'boundaries':[x for x in pair_rows if x['verdict']!='pass'],
                     'requirements':[x for x in stories if x['verdict']!='confirmed']},
        'requirements_not_registered':not stories,
        'resume_steps':steps if project.get('state')=='completed' else [],
        'resume_notes':['これは読み取り検査の再開計画で、ツールを自動実行したものではありません。',
                        '要件未登録ならユーザーの依頼から要件を整理。保留は追加確認を優先し、自動再生成しない。',
                        '未完成・失敗した制作では先に状態と原因を確認し、検査計画を実行しない。'],
        'scope':'この会話に保存した判定の集計。別会話の判定は流用しません。未確認・保留を合格にしません。'
                '要件リストの完全性、連続動作・音声・リップシンクは未検証。総合合否の自動判定ではありません。'}


async def export(production,chat,args):
    data=await report(production,chat,args)
    # Download contains no transcript, prompts, filesystem paths or credentials.
    def clean(value):
        if isinstance(value,dict):
            return {k:clean(v) for k,v in value.items() if k not in ('chat','file','clip_file','path','prompt','scene_versions')}
        if isinstance(value,list):return [clean(v) for v in value]
        return production.config.redact(value) if isinstance(value,str) else value
    data=clean(data)
    directory=production.config.data_dir/'reports'
    directory.mkdir(exist_ok=True,mode=0o700)
    file=directory/f'review_{uid()}.json'
    payload={'format_version':1,'exported_at_unix':time.time(),'report':data}
    file.write_text(json.dumps(payload,ensure_ascii=False,indent=2),encoding='utf-8')
    file.chmod(0o600)
    return {'exported':True,'file':str(file),'scope':'保存済み判定と再開計画のJSON。生成・検査を新たに実行したものではありません。'}
