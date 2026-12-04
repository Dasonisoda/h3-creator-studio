# Copyright 2026 YUZUKI. Licensed under the Apache License, Version 2.0.
# SPDX-License-Identifier: Apache-2.0
import pytest
from test_agent import config,setup


async def test_requires_visible_evidence_and_preserves_unknown(config,monkeypatch):
    agent,store,*_,chat=setup(config)
    async def project(*args,**kw):return {'state':'completed','scenes':[{'index':1},{'index':2}]}
    monkeypatch.setattr(agent.production,'project',project)
    args={'project_id':'p','requirement':'窓辺の人物','verdict':'confirmed','scene_indices':[1],'reason':'窓と人物が見える'}
    with pytest.raises(ValueError):await agent.production.call(chat,'record_story_check',args)
    store.scene_evidence(chat,'p','mv',1,True)
    result=await agent.production.call(chat,'record_story_check',args)
    assert result['unseen_scene_indices']==[2]
    with pytest.raises(ValueError):await agent.production.call(chat,'record_story_check',{**args,'scene_indices':[]})
    with pytest.raises(ValueError):await agent.production.call(chat,'record_story_check',{**args,'scene_indices':[99]})
    with pytest.raises(ValueError):await agent.production.call(chat,'record_story_check',{**args,'verdict':'not_observed','scene_indices':[]})
    await agent.production.call(chat,'record_story_check',{**args,'verdict':'uncertain','scene_indices':[]})
    store.scene_evidence(chat,'p','mv',2,True)
    await agent.production.call(chat,'record_story_check',{**args,'verdict':'not_observed','scene_indices':[]})
    assert store.snapshot(chat)['story_checks'][0]['verdict']=='not_observed'
    store.invalidate_scene(chat,'p','mv',2)
    assert store.snapshot(chat)['story_checks'][0]['verdict']=='unchecked'
    store.db.close()


async def test_unfinished_project_cannot_be_declared_missing(config,monkeypatch):
    agent,store,*_,chat=setup(config)
    async def project(*args,**kw):return {'state':'generating','scenes':[{'index':1}]}
    monkeypatch.setattr(agent.production,'project',project)
    store.scene_evidence(chat,'p','mv',1,True)
    with pytest.raises(ValueError):await agent.production.call(chat,'record_story_check',{
        'project_id':'p','requirement':'花束','verdict':'not_observed','scene_indices':[],'reason':'見えない'})
    store.db.close()
