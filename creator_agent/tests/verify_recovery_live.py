# Copyright 2026 YUZUKI. Licensed under the Apache License, Version 2.0.
# SPDX-License-Identifier: Apache-2.0
"""Opt-in fault injection only into the named six-second verification project."""
import asyncio
import hashlib
import json

from yuzu_agent.config import Config
from yuzu_agent.mcp_client import StudioMCP
from yuzu_agent.production import Production

PROJECT = 'a5a703cef70b'


def unpack(result):
    if result.get('isError'):
        raise RuntimeError('Studio operation failed; do not replay automatically')
    return json.loads(next(x['text'] for x in result['content'] if x['type']=='text'))


async def main():
    config=Config.load()
    directory=config.data_dir/'recovery-verification'
    directory.mkdir(exist_ok=True)
    report=directory/'report.json'
    if report.exists():
        print('Existing recovery report; inspect manually rather than replaying:',report)
        return
    source=config.studio_root/'outputs'/'mv'/PROJECT/'vocals.wav'
    backup=source.with_name('vocals.recovery-probe-backup.wav')
    if backup.exists() or not source.is_file():
        raise RuntimeError('Unexpected intermediate audio state; no file was changed')
    digest=hashlib.sha256(source.read_bytes()).hexdigest()
    mcp=StudioMCP(config);await mcp.start()
    state={'project_id':PROJECT,'source':str(source),'backup':str(backup),'source_sha256':digest}
    def save():report.write_text(json.dumps(state,ensure_ascii=False,indent=2))
    async def call(name,**args):return unpack(await mcp.call(name,args))
    async def wait():
        for _ in range(40):
            p=await call('wait_for_project',project_id=PROJECT,kind='mv',timeout_s=30)
            print('STATE',p['state'],p.get('message'),flush=True)
            if p['state'] in ('completed','failed','paused','cancelled'):return p
        raise RuntimeError('Timed out; no resubmission')
    try:
        status=await call('studio_status')
        if status['active_jobs']:raise RuntimeError('Other jobs active; defer verification')
        before=await call('get_project',project_id=PROJECT,kind='mv')
        assert before['title']=='regen-probe-6s' and before['state']=='completed'
        assert len(before['scenes'])==1
        takes=await call('list_scene_takes',project_id=PROJECT,kind='mv',index=1)
        state['before']=before;state['before_takes']=takes;save()
        try:
            source.rename(backup)
            await call('retry_scene',project_id=PROJECT,kind='mv',index=1,seed=20261204,render=True)
            failed=await wait()
            assert failed['state']=='failed' and failed['scenes'][0]['status']=='failed'
            state['observed_failure']=failed;save()
        finally:
            if backup.exists():
                if source.exists():raise RuntimeError('Source unexpectedly recreated; backup preserved')
                backup.rename(source)
        assert hashlib.sha256(source.read_bytes()).hexdigest()==digest
        state['intermediate_restored']=True;save()
        state['recovery_submitted']=True;save()
        await Production(config,None,mcp).call(None,'recover_project',{'project_id':PROJECT,'kind':'mv'})
        result=await wait()
        assert result['state']=='completed' and result.get('output')
        after=await call('list_scene_takes',project_id=PROJECT,kind='mv',index=1)
        assert {x['id'] for x in takes['takes']} <= {x['id'] for x in after['takes']}
        state['completed']=result;state['after_takes']=after;save()
        print('FAILURE / FILE RESTORATION / AGENT RECOVERY / COMPLETION / OLD TAKES PRESERVED OK',flush=True)
    finally:
        if backup.exists() and not source.exists():backup.rename(source)
        await mcp.close()


if __name__=='__main__':asyncio.run(main())
