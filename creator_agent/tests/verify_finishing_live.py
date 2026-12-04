# Copyright 2026 YUZUKI. Licensed under the Apache License, Version 2.0.
# SPDX-License-Identifier: Apache-2.0
"""Opt-in real ffmpeg + Studio import smoke test using a two-second synthetic clip."""
import asyncio
import json
from dataclasses import replace
from pathlib import Path
import httpx
from yuzu_agent.config import Config
from yuzu_agent.store import Store
from yuzu_agent.finishing import Finishing


async def main():
    config=Config.load()
    directory=config.data_dir/'finishing-verification';directory.mkdir(exist_ok=True)
    source=directory/'integration-source.mp4'
    process=await asyncio.create_subprocess_exec('ffmpeg','-nostdin','-y','-v','error','-f','lavfi','-i','color=c=black:s=160x90:r=25',
        '-t','2','-c:v','libx264','-pix_fmt','yuv420p',str(source))
    assert await process.wait()==0
    async with httpx.AsyncClient(base_url=config.studio_url,timeout=30) as client:
        with source.open('rb') as f:r=await client.post('/api/uploads',files={'files':('integration-source.mp4',f,'video/mp4')})
        r.raise_for_status();record=r.json()[0]
    config=replace(config,data_dir=directory/'state')
    store=Store(config.data_dir);chat=store.new_chat();finisher=Finishing(config,store)
    result=await finisher.start(chat,{'media_id':record['id'],'aspect':'9:16','fit':'pad',
        'subtitles':[{'start':0.1,'end':1.8,'text':'休日の午後 — 動作確認'}]})
    await finisher.tasks[result['job_id']]
    result=finisher.status(result['job_id'],chat)
    print(json.dumps(result,ensure_ascii=False),flush=True)
    assert result['status']=='completed'
    process=await asyncio.create_subprocess_exec('ffprobe','-v','error','-select_streams','v:0','-show_entries',
        'stream=width,height','-of','json',result['outputs'][0]['file'],stdout=asyncio.subprocess.PIPE)
    output,_=await process.communicate();dimensions=json.loads(output)['streams'][0]
    assert dimensions=={'width':720,'height':1280}
    print('Real export, Japanese subtitles, 9:16 padding and Studio import: OK',flush=True)
    store.db.close()


if __name__=='__main__':asyncio.run(main())
