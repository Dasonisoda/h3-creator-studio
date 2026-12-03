# Copyright 2026 YUZUKI. Licensed under the Apache License, Version 2.0.
# SPDX-License-Identifier: Apache-2.0
"""Opt-in Studio basic edit/export integration test using the synthetic finishing fixture."""
import asyncio
from dataclasses import replace
import json
from yuzu_agent.config import Config
from yuzu_agent.store import Store
from yuzu_agent.production import Production


async def main():
    config=Config.load()
    config=replace(config,data_dir=config.data_dir/'edit-verification')
    store=Store(config.data_dir);chat=store.new_chat();production=Production(config,store,None)
    data=await production.call(chat,'prepare_edit',{'name':'Agent integration edit verification',
        'clips':[{'id':'d12141d838f1','kind':'video','in':0,'out':1},{'id':'d12141d838f1','kind':'video','in':1,'out':2}],
        'audio_mode':'original'})
    print('EDIT CREATED',data['id'],flush=True)
    data=await production.call(chat,'export_edit',{'edit_id':data['id']})
    for _ in range(90):
        await asyncio.sleep(1)
        data=await production.call(chat,'get_edit',{'edit_id':data['id']})
        if data.get('error'):raise RuntimeError(data['error'])
        if data.get('output'):
            print('BASIC EDIT / TRIM / EXPORT OK',data['output']['id'],data['output']['url'],flush=True)
            break
    else:raise RuntimeError('Export did not finish in 90 seconds')
    store.db.close()


if __name__=='__main__':asyncio.run(main())
