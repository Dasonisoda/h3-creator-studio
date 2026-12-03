# Copyright 2026 YUZUKI. Licensed under the Apache License, Version 2.0.
# SPDX-License-Identifier: Apache-2.0
import json
from test_agent import config,setup
from yuzu_agent.review_report import scene_version


async def test_report_marks_missing_checks_and_does_not_claim_overall_pass(config,monkeypatch):
    agent,store,mcp,_,chat=setup(config)
    scenes=[{'index':i,'status':'done','start':i*5,'end':i*5+5} for i in (1,2,3)]
    async def call(*args):return {'content':[{'type':'text','text':json.dumps({'state':'completed','scenes':scenes})}]}
    monkeypatch.setattr(mcp,'call',call)
    memo=store.production(chat)
    memo['scene_versions']={f'mv:p:{s["index"]}':scene_version(s,agent.media.outputs) for s in scenes}
    store.save_production(chat,memo)
    store.scene_evidence(chat,'p','mv',1,True)
    store.execute("UPDATE scene_checks SET verdict='pass' WHERE chat=?",(chat,))
    result=await agent.production.call(chat,'get_review_report',{'project_id':'p'})
    assert [s['index'] for s in result['attention']['scenes']]==[2,3]
    assert len(result['attention']['boundaries'])==2
    assert result['resume_steps'][0]['args']['scenes']==[2,3]
    assert all(x['tool'] in ('preview_scenes','preview_continuity') for x in result['resume_steps'])
    assert result['requirements_not_registered']
    assert 'overall_pass' not in result
    scenes[0]['status']='pending'
    result=await agent.production.call(chat,'get_review_report',{'project_id':'p'})
    assert result['scene_checks'][0]['verdict']=='unchecked'
    store.db.close()


async def test_export_is_downloadable_and_excludes_internal_fields(config,monkeypatch):
    agent,store,mcp,_,chat=setup(config)
    async def call(*args):return {'content':[{'type':'text','text':json.dumps({'state':'completed','scenes':[{'index':1,'status':'done'}]})}]}
    monkeypatch.setattr(mcp,'call',call)
    raw=await agent.production.call(chat,'export_review_report',{'project_id':'p'})
    from pathlib import Path
    file=Path(raw['file']);data=json.loads(file.read_text())
    assert data['format_version']==1
    assert data['report']['requirements_not_registered']
    assert file.stat().st_mode&0o777==0o600
    normalized=agent.media.normalize({'content':[{'type':'text','text':json.dumps(raw)}]})
    assert normalized['assets'][0]['mime']=='application/json'
    assert normalized['assets'][0]['url'] in normalized['text']
    asset=normalized['assets'][0]['url'].split('/')[-1]
    assert agent.media.resolve(asset)[0]==str(file)
    secret=config.data_dir/'secret.json';secret.write_text('{"secret":true}')
    assert agent.media.register(secret) is None
    file.unlink();file.symlink_to(secret)
    assert agent.media.resolve(asset) is None
    store.db.close()


async def test_unfinished_project_has_no_resume_actions(config,monkeypatch):
    agent,store,mcp,_,chat=setup(config)
    async def call(*args):return {'content':[{'type':'text','text':json.dumps({'state':'generating','scenes':[{'index':1,'status':'running'}]})}]}
    monkeypatch.setattr(mcp,'call',call)
    result=await agent.production.call(chat,'get_review_report',{'project_id':'p'})
    assert result['resume_steps']==[]
    store.db.close()
