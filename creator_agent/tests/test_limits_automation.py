# Copyright 2026 YUZUKI. Licensed under the Apache License, Version 2.0.
# SPDX-License-Identifier: Apache-2.0
import json
import pytest
from test_agent import config,setup
from yuzu_agent.llm import LLM
from yuzu_agent.automation import Budgets
from yuzu_agent.finishing import srt_text


async def test_output_limit_retry_discards_partial_tool_call(config):
    llm=LLM(config);calls=[]
    async def request(method,path,payload):
        calls.append(payload)
        if len(calls)==1:return {'choices':[{'finish_reason':'length','message':{'role':'assistant','tool_calls':[{'partial':True}]}}]}
        return {'choices':[{'finish_reason':'stop','message':{'role':'assistant','content':'短い評価'}}],'usage':{'completion_tokens':150}}
    llm.request=request
    original=[{'role':'system','content':'system'},{'role':'user','content':'確認'}]
    result=await llm.complete(original,[])
    assert result['content']=='短い評価' and 'tool_calls' not in result
    assert [p['max_tokens'] for p in calls]==[8192,16384]
    assert original[0]['content']=='system'
    assert llm.last_completion['usage']['completion_tokens']==150


async def test_second_truncation_stops_without_third_retry(config):
    llm=LLM(config);calls=[]
    async def request(*args):
        calls.append(1);return {'choices':[{'finish_reason':'length'}]}
    llm.request=request
    with pytest.raises(RuntimeError,match='16384'):await llm.complete([],[])
    assert len(calls)==2


def test_budget_cannot_be_used_for_unreviewed_or_different_scene(config):
    agent,store,*_,chat=setup(config);budget=Budgets(store)
    budget.grant(chat,'project-1','mv',2,1)
    args={'project_id':'project-1','index':1}
    assert not budget.consume(chat,'retry_scene',args)
    store.scene_evidence(chat,'project-1','mv',1,True)
    store.execute("UPDATE scene_checks SET verdict='revise' WHERE chat=?",(chat,))
    assert not budget.consume(chat,'generate_video',args)
    assert not budget.consume(chat,'retry_scene',{**args,'project_id':'project-2'})
    assert budget.consume(chat,'retry_scene',args)
    assert budget.consume(chat,'retry_scene',args)
    assert not budget.consume(chat,'retry_scene',args)
    budget.revoke(chat,'project-1')
    assert not budget.consume(chat,'recover_project',args)
    store.db.close()


async def test_recovery_does_not_retry_running_or_completed_scenes(config):
    agent,store,mcp,llm,chat=setup(config)
    async def project(*args,**kw):return {'state':'running','scenes':[{'index':1,'status':'done'}]}
    agent.production.project=project
    with pytest.raises(ValueError):await agent.production.call(chat,'recover_project',{'project_id':'project-1'})
    assert not mcp.calls
    async def failed(*args,**kw):return {'state':'failed','scenes':[{'index':1,'status':'done'},{'index':2,'status':'failed'}]}
    agent.production.project=failed
    await agent.production.call(chat,'recover_project',{'project_id':'project-1'})
    assert mcp.calls[0]==('retry_scene',{'project_id':'project-1','kind':'mv','index':2,'render':True})
    store.db.close()


def test_subtitles_validate_times_and_preserve_japanese():
    assert '00:00:01,250 --> 00:00:02,500' in srt_text([{'start':1.25,'end':2.5,'text':'休日の午後'}])
    with pytest.raises(ValueError):srt_text([{'start':3,'end':2,'text':'逆転'}])


def test_take_comparison_registers_saved_clips_only(config):
    agent,store,mcp,llm,chat=setup(config)
    outputs=config.studio_root/'outputs';outputs.mkdir(parents=True)
    (outputs/'a.mp4').write_bytes(b'a');(outputs/'b.mp4').write_bytes(b'b')
    data={'active_take_id':'b','takes':[{'id':'a','clip_url':'/outputs/a.mp4'},{'id':'b','clip_url':'/outputs/b.mp4'},{'id':'unsafe','clip_url':'/etc/passwd'}]}
    agent.remember_result(chat,'list_scene_takes',{'project_id':'p','index':1,'preview_ids':['a','b']},{'objects':[data]})
    comparison=store.snapshot(chat)['comparisons'][0]
    assert len(comparison['takes'])==2 and comparison['takes'][1]['active']
    store.db.close()


def test_failed_project_recovery_is_only_queued_with_permission(config):
    agent,store,mcp,llm,chat=setup(config)
    watch={'chat':chat,'type':'project','id':'project-1','kind':'mv'}
    result={'objects':[{'project_id':'project-1','state':'failed'}],'text':'failed scene 2','assets':[]}
    agent.queue_review(watch,result)
    assert store.db.execute('SELECT count(*) FROM reviews').fetchone()[0]==0
    agent.budgets.grant(chat,'project-1','mv',0,1)
    agent.queue_review(watch,result)
    data=json.loads(store.db.execute('SELECT data FROM reviews').fetchone()[0])
    assert data['recovery'] is True
    store.db.close()
