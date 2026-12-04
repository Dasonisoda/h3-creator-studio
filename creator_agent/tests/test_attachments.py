# Copyright 2026 YUZUKI. Licensed under the Apache License, Version 2.0.
# SPDX-License-Identifier: Apache-2.0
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
    def respond(request):
        calls.append(request)
        assert request.url.path == '/api/uploads'
        assert b'character.png' in request.content
        return httpx.Response(200, json=[{'id':'image-test','kind':'image','url':'/outputs/uploads/test.png'}])
    monkeypatch.setattr(server.httpx, 'AsyncClient', lambda **kw: real_client(transport=httpx.MockTransport(respond), **kw))
    llm = MockLLM()
    app = create_app(config, MockMCP(), llm)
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
            assert len(calls) == 1
            r = await c.post(f'/api/chats/{chat}/attachments', files={'file':('evil.html',b'html','text/html')})
            assert r.status_code == 415
            r = await c.post(f'/api/chats/{chat}/attachments', files={'file':('empty.wav',b'','audio/wav')})
            assert r.status_code == 422
