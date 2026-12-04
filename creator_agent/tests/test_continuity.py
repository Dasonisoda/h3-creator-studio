# Copyright 2026 YUZUKI. Licensed under the Apache License, Version 2.0.
# SPDX-License-Identifier: Apache-2.0
import pytest
from test_agent import config,setup


async def test_requires_both_latest_scenes_and_invalidates_neighbors(config):
    agent,store,*_,chat=setup(config)
    args={'project_id':'p','index':1,'verdict':'pass','issues':[]}
    store.scene_evidence(chat,'p','mv',1,True)
    with pytest.raises(ValueError):await agent.production.call(chat,'record_continuity_check',args)
    store.scene_evidence(chat,'p','mv',2,True)
    await agent.production.call(chat,'record_continuity_check',args)
    store.scene_evidence(chat,'p','mv',3,True)
    await agent.production.call(chat,'record_continuity_check',{**args,'index':2})
    assert all(x['verdict']=='pass' for x in store.snapshot(chat)['continuity_checks'])
    store.invalidate_scene(chat,'p','mv',2)
    assert all(x['verdict']=='unchecked' for x in store.snapshot(chat)['continuity_checks'])
    with pytest.raises(ValueError):await agent.production.call(chat,'record_continuity_check',args)
    store.db.close()


async def test_preview_is_bounded_and_uses_real_scene_indices(config,monkeypatch):
    agent,store,mcp,_,chat=setup(config)
    async def project(*args,**kw):return {'scenes':[{'index':i} for i in range(1,9)]}
    monkeypatch.setattr(agent.production,'project',project)
    await agent.production.call(chat,'preview_continuity',{'project_id':'p','index':4})
    assert mcp.calls[-1]==('preview_scenes',{'project_id':'p','kind':'mv','scenes':[4,5,6,7],'frames':4})
    with pytest.raises(ValueError):
        await agent.production.call(chat,'preview_continuity',{'project_id':'p','index':8})
    store.db.close()


def test_saved_quality_records_do_not_restart_project_monitor(config):
    agent,store,*_,chat=setup(config)
    agent.track(chat,'get_project',{'kind':'mv'},[{'project_id':'p','state':'completed'}])
    agent.track(chat,'record_continuity_check',{},[{'project_id':'p','saved':True,'verdict':'pass'}])
    watches=store.snapshot(chat)['watches']
    assert len(watches)==1 and not watches[0]['active']
    assert watches[0]['data']['state']=='completed'
    agent.track(chat,'record_scene_check',{},[{'project_id':'unknown','saved':True}])
    assert len(store.snapshot(chat)['watches'])==1
    store.db.close()
