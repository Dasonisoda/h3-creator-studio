# Copyright 2026 YUZUKI. Licensed under the Apache License, Version 2.0.
# SPDX-License-Identifier: Apache-2.0
import json
import pytest
from PIL import Image
from test_agent import config, setup
from yuzu_agent.llm import LLM


@pytest.mark.parametrize('reply,expected', [('緑',True),('green',True),('画像を確認できません',False)])
async def test_connection_checks_actual_image_response(config, reply, expected):
    llm = LLM(config)
    calls = []
    async def request(method, path, payload=None):
        calls.append((path,payload))
        if path == 'models':
            return {'data':[{'id':'test','architecture':{'input_modalities':['text','image']}}]}
        assert payload['messages'][0]['content'][1]['image_url']['url'].startswith('data:image/png;base64,')
        assert payload['tools']
        return {'choices':[{'message':{'content':reply}}]}
    llm.request = request
    result = await llm.check_connection()
    assert result['ok'] and result['vision'] is expected
    await llm.ensure_capabilities()
    assert len(calls) == 2


async def test_failed_probe_clears_previous_vision(config):
    llm = LLM(config)
    llm.capabilities = {'vision':True}
    async def request(method,path,payload=None):
        if path == 'models': return {'data':[{'id':'test'}]}
        raise RuntimeError('LLM HTTP 400')
    llm.request = request
    assert (await llm.check_connection())['vision'] is False


@pytest.mark.parametrize('vision',[True,False])
async def test_agent_passes_images_only_when_verified_and_keeps_db_small(config,vision):
    agent,store,mcp,llm,chat = setup(config)
    config.studio_root.joinpath('outputs').mkdir(parents=True)
    path = config.studio_root / 'outputs' / 'character.png'
    Image.new('RGB',(1600,1200),'green').save(path)
    asset = agent.media.register(path)
    async def capabilities(): return {'vision':vision}
    llm.ensure_capabilities = capabilities
    attachment = {'media_id':'character-1','kind':'image','name':'character.png','asset':asset}
    agent.submit(chat,'このキャラクターを説明して',[attachment])
    await agent.tasks[chat]
    content = llm.requests[0][-2]['content']      # [-1] は現在の状態メッセージ
    if vision:
        assert isinstance(content,list)
        assert content[1]['image_url']['url'].startswith('data:image/jpeg;base64,')
    else:
        assert isinstance(content,str) and 'character-1' in content
    assert 'data:image' not in str(store.messages(chat))
    store.db.close()


async def test_single_image_review_sees_only_the_new_image_and_the_original_prompt(config):
    """単発の生成の確認では、その生成の結果 1 枚と元の指示だけを渡す(前の完成品を「参照画像」と取り違えた。2026-12-04)。"""
    agent,store,mcp,llm,chat = setup(config)
    store.set_review_mode(chat, 'on')
    config.studio_root.joinpath('outputs').mkdir(parents=True)
    assets = []
    for name in ('old.png','new.png'):
        path = config.studio_root / 'outputs' / name
        Image.new('RGB',(64,64),'red').save(path)
        assets.append(agent.media.register(path))
    async def capabilities(): return {'vision':True}
    llm.ensure_capabilities = capabilities
    agent.visual_message(chat,'前の完成品',[assets[0]])
    store.event(chat,'tool_start',{'name':'generate_image','args':{'prompt':'a small red apple','wait':False}})
    store.event(chat,'tool_result',{'name':'generate_image','text':json.dumps({'job_id':'job-9','status':'preparing'})})
    await agent.review(chat,'r1',{'type':'job','id':'job-9','kind':'','text':'{"job_id": "job-9", "status": "completed"}','assets':[assets[1]],'recovery':False})
    sent = llm.requests[0]
    images = [p for m in sent if isinstance(m.get('content'),list) for p in m['content'] if p.get('type')=='image_url']
    assert len(images) == 1                                                    # 新しい 1 枚だけ
    review = next(m for m in sent if isinstance(m.get('content'),list))['content'][0]['text']
    assert 'a small red apple' in review and '参照画像: なし' in review and '比べないでください' in review
    assert chat not in agent.latest_images_only
    store.db.close()


def test_review_mode_gates_automatic_reviews(config):
    """自動確認: 標準なら、LLM の目が参考(E4B)のとき単発は確認しない。すべてなら確認する。しないなら MV も確認しない。"""
    import dataclasses
    agent,store,mcp,llm,chat = setup(config)
    agent.config = dataclasses.replace(config, provider='studio'); llm.model_key = 'e4b'
    job = {'chat':chat,'type':'job','id':'job-1','kind':''}
    done = {'objects':[{'job_id':'job-1','status':'completed'}],'assets':[{'url':'/media/x','mime':'image/png','name':'x.png'}],'text':'done'}
    queued = lambda: store.db.execute('SELECT count(*) FROM reviews').fetchone()[0]
    agent.queue_review(job, done)
    texts = [e['text'] for e in store.snapshot(chat)['events'] if e['kind'] == 'notice']
    assert queued() == 0 and any('自動では確認していません' in t for t in texts)
    assert sum('新しい会話で頼むと確実' in t for t in texts) == 1          # 縮退の案内は 1 回だけ
    store.set_review_mode(chat,'on'); agent.queue_review(job, done)
    assert queued() == 1
    store.set_review_mode(chat,'off')
    project = {'chat':chat,'type':'project','id':'mv-1','kind':'mv'}
    agent.queue_review(project, {'objects':[{'project_id':'mv-1','state':'completed','scenes':[]}],'assets':[],'text':'mv done'})
    assert queued() == 1 and '「しない」' in store.snapshot(chat)['events'][-1]['text']
    store.set_review_mode(chat,'auto'); llm.model_key = '12b'
    agent.queue_review({**job,'id':'job-2'}, {**done,'objects':[{'job_id':'job-2','status':'completed'}],'text':'done 2'})
    assert queued() == 2                                                       # 信じられる目なら標準でも単発を確認
    store.db.close()
