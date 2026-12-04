# Copyright 2026 YUZUKI. Licensed under the Apache License, Version 2.0.
# SPDX-License-Identifier: Apache-2.0
import json
import pytest
from PIL import Image
from test_agent import config, setup


def text(data):return {'content':[{'type':'text','text':json.dumps(data)}]}


async def fixture(agent, config, monkeypatch, url='/outputs/reference.png'):
    outputs=config.studio_root/'outputs';outputs.mkdir(parents=True)
    Image.new('RGB',(32,32),'green').save(outputs/'reference.png')
    file=str(outputs/url.removeprefix('/outputs/'))
    async def call(name,args):
        if name=='get_project':return text({'params':{'image_id':'reference'}})
        if name=='list_media':return {'content':[{'type':'text','text':json.dumps(r)} for r in ({'id':'other','file':file},{'id':'reference','file':file})]}   # FastMCP はリストを 1 件ずつの text に分ける
        if name=='check_character':return {'isError':True,'content':[{'type':'text','text':'not installed'}]}
        assert name=='preview_scenes' and args['scenes']==[1]
        return {'content':[{'type':'text','text':'rows top to bottom are scenes [1]'},
            {'type':'image','mimeType':'image/jpeg','data':'c2NlbmU='}]}
    monkeypatch.setattr(agent.mcp,'call',call)


async def test_reference_then_scene(config,monkeypatch):
    agent,store,*_,chat=setup(config)
    await fixture(agent,config,monkeypatch)
    result=await agent.production.call(chat,'compare_character',{'project_id':'p','index':1})
    images=[c for c in result['content'] if c['type']=='image']
    assert len(images)==2 and images[1]['data']=='c2NlbmU='
    assert '参照画像ID: reference' in result['content'][0]['text']
    normalized=agent.media.normalize(result)
    targets=agent.remember_result(chat,'compare_character',{'project_id':'p','index':1},normalized)
    assert targets[0]['asset_url']==normalized['assets'][-1]['url']
    store.db.close()


async def test_reference_path_escape_rejected(config,monkeypatch):
    agent,store,*_,chat=setup(config)
    await fixture(agent,config,monkeypatch,'/outputs/../../secret.png')
    with pytest.raises(ValueError,match='ファイル'):
        await agent.production.call(chat,'compare_character',{'project_id':'p','index':1})
    store.db.close()


async def test_missing_reference_is_not_guessed(config,monkeypatch):
    agent,store,*_,chat=setup(config)
    async def project(*args,**kw):return {'params':{}}
    monkeypatch.setattr(agent.production,'project',project)
    with pytest.raises(ValueError,match='推測'):
        await agent.production.call(chat,'compare_character',{'project_id':'p','index':1})
    store.db.close()
