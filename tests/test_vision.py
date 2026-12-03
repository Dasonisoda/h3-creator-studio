# Copyright 2026 YUZUKI. Licensed under the Apache License, Version 2.0.
# SPDX-License-Identifier: Apache-2.0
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
