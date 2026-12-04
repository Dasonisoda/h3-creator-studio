# Copyright 2026 YUZUKI. Licensed under the Apache License, Version 2.0.
# SPDX-License-Identifier: Apache-2.0
import json
from pathlib import Path
import httpx
import pytest
from test_agent import MockMCP, MockLLM, config
from yuzu_agent.server import create_app


async def test_upload_and_conversation_reference(config, monkeypatch):
    from yuzu_agent import server
    real_client = httpx.AsyncClient
    config.studio_root.joinpath('outputs/uploads').mkdir(parents=True)
    config.studio_root.joinpath('outputs/uploads/test.png').write_bytes(b'preview')
    calls = []
    mcp = MockMCP()
    async def call(name, args):
        assert name == 'upload_media'
        staged = Path(args['path'])
        assert staged.is_file() and staged.name.endswith('-character.png') and staged.read_bytes() == b'image'
        calls.append(args)
        return {'content':[{'type':'text','text':json.dumps({'id':'image-test','kind':'image',
            'file':str(config.studio_root/'outputs/uploads/test.png')})}]}
    mcp.call = call
    llm = MockLLM()
    app = create_app(config, mcp, llm)
    async with app.router.lifespan_context(app):
        async with real_client(transport=httpx.ASGITransport(app=app), base_url='http://testserver', headers={'X-Yuzu-Request':'1'}) as c:
            chat = (await c.post('/api/chats')).json()['id']
            r = await c.post(f'/api/chats/{chat}/attachments', files={'file':('character.png',b'image','image/png')})
            assert r.status_code == 200
            a = r.json()
            assert a['media_id'] == 'image-test' and a['asset']['url'].startswith('/media/')
            assert (await c.get(a['asset']['url'])).status_code == 200
            other = (await c.post('/api/chats')).json()['id']
            r = await c.post(f'/api/chats/{other}/messages',json={'text':'use','attachment_ids':[a['attachment_id']]})
            assert r.status_code == 422
            r = await c.post(f'/api/chats/{chat}/messages',json={'text':'この人物を使って','attachment_ids':[a['attachment_id']]})
            assert r.status_code == 202
            task = app.state.agent.tasks.get(chat)
            if task: await task
            assert 'image-test' in llm.requests[0][-1]['content']
            snapshot = (await c.get(f'/api/chats/{chat}')).json()
            assert snapshot['events'][0]['attachments'][0]['media_id'] == 'image-test'
            assert len(calls) == 1 and not list((config.data_dir/'inbox').iterdir())
            r = await c.post(f'/api/chats/{chat}/attachments', files={'file':('evil.html',b'html','text/html')})
            assert r.status_code == 415
            r = await c.post(f'/api/chats/{chat}/attachments', files={'file':('empty.wav',b'','audio/wav')})
            assert r.status_code == 422
