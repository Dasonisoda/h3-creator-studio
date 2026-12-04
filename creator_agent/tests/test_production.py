# Copyright 2026 YUZUKI. Licensed under the Apache License, Version 2.0.
# SPDX-License-Identifier: Apache-2.0
import json
import pytest
from test_agent import config, setup, call, pending, tool
from test_review import preview
from yuzu_agent.store import Store
from yuzu_agent.production import tool_summary


async def test_production_memo_is_saved_and_injected_after_restart(config):
    agent,store,mcp,llm,chat = setup(config,call('update_production',{'changes':{
        'concept':'休日の午後','aspect':'9:16','decisions':['縦型はユーザー指定'],'avoid':['衣装変更']}}))
    agent.submit(chat,'休日の午後の縦型MV')
    await agent.tasks[chat]
    assert not mcp.calls
    assert store.production(chat)['concept'] == '休日の午後'
    assert '休日の午後' not in llm.requests[1][0]['content']      # system prompt は固定
    assert '休日の午後' in llm.requests[1][-1]['content']      # 制作メモは末尾の状態メッセージに
    store.db.close()
    store = Store(config.data_dir)
    assert store.production(chat)['aspect'] == '9:16'
    assert store.production(chat)['avoid'] == ['衣装変更']
    store.db.close()


async def test_memo_records_are_written_by_code_not_llm(config):
    agent,store,mcp,llm,chat = setup(config,call('update_production',{'changes':{
        'stage':'finished','requests':['でっちあげ'],'operations':['x'],'song_analysis':'y','concept':'夕暮れ'}}))
    agent.submit(chat,'夕暮れの MV を作りたい')
    await agent.tasks[chat]
    memo = store.production(chat)
    assert memo['concept'] == '夕暮れ'
    assert memo['stage'] == 'planning' and memo['requests'] == ['夕暮れの MV を作りたい']
    assert 'operations' not in memo and 'song_analysis' not in memo
    agent.submit(chat,'縦型にして')
    await agent.tasks[chat]
    assert store.production(chat)['requests'] == ['夕暮れの MV を作りたい','縦型にして']
    memo = store.production(chat); memo['last_error'] = '参照画像が見つかりません'; store.save_production(chat, memo)
    agent.submit(chat,'もう一度')
    await agent.tasks[chat]
    assert 'last_error' not in store.production(chat)
    store.db.close()


async def test_trial_is_short_and_requires_approval(config):
    agent,store,mcp,llm,chat = setup(config,call('generate_trial',{'prompt':'A person walking','image_id':'image-1','aspect':'9:16'}))
    agent.submit(chat,'短い試作')
    task = agent.tasks[chat]
    a = await pending(agent,store,chat)
    assert not mcp.calls
    agent.decide(chat,a['id'],True)
    await task
    assert mcp.calls[0][0] == 'generate_video'
    assert mcp.calls[0][1]['seconds'] == 5
    assert mcp.calls[0][1]['resolution'] == '512x896'
    assert store.production(chat)['stage'] == 'trial'
    store.db.close()


async def test_cannot_record_scene_without_actual_frame_evidence(config):
    agent,store,*_,chat = setup(config)
    store.scene_evidence(chat,'mv-1','mv',1)
    args={'project_id':'mv-1','index':1,'verdict':'pass','issues':[]}
    with pytest.raises(ValueError): await agent.production.call(chat,'record_scene_check',args)
    store.scene_evidence(chat,'mv-1','mv',1,True)
    await agent.production.call(chat,'record_scene_check',args)
    assert store.snapshot(chat)['scene_checks'][0]['verdict'] == 'pass'
    store.invalidate_scene(chat,'mv-1','mv',1)
    assert store.snapshot(chat)['scene_checks'][0]['verdict'] == 'unchecked'
    with pytest.raises(ValueError): await agent.production.call(chat,'record_scene_check',args)
    store.db.close()


async def test_old_preview_cannot_restore_evidence_after_scene_retry(config):
    agent,store,mcp,llm,chat = setup(config)
    async def cap(): return {'vision':True}
    llm.ensure_capabilities=cap
    result=agent.media.normalize({'content':[{'type':'text','text':'rows top to bottom are scenes [1].'},preview()]})
    args={'project_id':'mv-1','kind':'mv','scenes':[1]}
    targets=agent.remember_result(chat,'preview_scenes',args,result)
    agent.visual_message(chat,'Scene 1 preview',result['assets'],targets)
    store.invalidate_scene(chat,'mv-1','mv',1)
    store.status(chat,'thinking')
    await agent.run(chat)
    assert store.snapshot(chat)['scene_checks'][0]['evidence'] == 0
    assert '_scene_targets' not in str(llm.requests)
    store.db.close()


async def test_scene_verdict_can_follow_delivered_preview(config):
    agent,store,mcp,llm,chat = setup(config,
        call('preview_scenes',{'project_id':'mv-1','scenes':[1]}),
        call('record_scene_check',{'project_id':'mv-1','index':1,'verdict':'revise','issues':['手が崩れている'],'fix':'手をフレーム外へ'}))
    mcp.tools['preview_scenes']=tool('preview_scenes',{'project_id':{'type':'string'},'scenes':{'type':'array','items':{'type':'integer'}}},['project_id'])
    async def cap(): return {'vision':True}
    llm.ensure_capabilities=cap
    async def response(name,args):
        return {'content':[{'type':'text','text':'rows top to bottom are scenes [1].'},preview()]}
    mcp.call=response
    agent.submit(chat,'シーン1を確認')
    await agent.tasks[chat]
    check=store.snapshot(chat)['scene_checks'][0]
    assert check['verdict']=='revise' and check['evidence']==1
    assert check['data']['fix']=='手をフレーム外へ'
    store.db.close()


async def test_finishing_calls_are_scoped_to_studio_ids(config):
    agent,store,mcp,llm,chat=setup(config)
    async def call(name,args):
        mcp.calls.append((name,args))
        return {'content':[{'type':'text','text':json.dumps({'id':'edit-1','edit_id':'edit-1'})}]}
    mcp.call=call
    await agent.production.call(chat,'prepare_edit',{'name':'仕上げ','clips':[{'id':'video-1','kind':'video','in':1,'out':4}],'audio_mode':'mix','song_id':'song-1','song_db':-9})
    assert mcp.calls[0][0]=='create_edit'
    assert mcp.calls[0][1]['state']['audio']['song_db']==-9
    await agent.production.call(chat,'export_edit',{'edit_id':'edit-1'})
    assert mcp.calls[1]==('export_edit',{'edit_id':'edit-1'})
    with pytest.raises(ValueError): agent.validated('get_edit',{'edit_id':'../secret'})
    store.db.close()


def test_approval_summary_explains_full_production_vs_trial():
    summary=tool_summary('create_music_video',{'image_id':'a','song_id':'b','aspect':'9:16'},{'workflow':'trial_first'})
    assert '全体の制作' in summary['text'] and '9:16' in summary['text']


def test_external_scene_replacement_invalidates_old_verdict(config):
    agent,store,*_,chat=setup(config)
    args={'project_id':'mv-1','kind':'mv'}
    def result(file): return {'objects':[{'scenes':[{'index':1,'status':'done','clip_file':file}]}]}
    agent.remember_result(chat,'get_project',args,result('take-1.mp4'))
    store.scene_evidence(chat,'mv-1','mv',1,True)
    store.execute("UPDATE scene_checks SET verdict='pass' WHERE chat=?",(chat,))
    agent.remember_result(chat,'get_project',args,result('take-2.mp4'))
    scene=store.snapshot(chat)['scene_checks'][0]
    assert scene['verdict']=='unchecked' and scene['evidence']==0
    store.db.close()


def test_analysis_results_are_bound_to_material_ids(config):
    agent,store,*_,chat=setup(config)
    agent.remember_result(chat,'listen_song',{'song_id':'song-one'},{'text':'明るい曲','objects':[]})
    agent.remember_result(chat,'listen_song',{'song_id':'song-two'},{'text':'静かな曲','objects':[]})
    memo=store.production(chat)
    assert memo['analyses']['song:song-one']=='明るい曲'
    assert memo['analyses']['song:song-two']=='静かな曲'
    store.db.close()
