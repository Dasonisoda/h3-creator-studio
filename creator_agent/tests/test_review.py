# Copyright 2026 YUZUKI. Licensed under the Apache License, Version 2.0.
# SPDX-License-Identifier: Apache-2.0
import asyncio
import base64
import io
import json

from PIL import Image
from test_agent import config, setup, call, pending


def preview():
    out = io.BytesIO()
    Image.new('RGB',(100,100),'red').save(out,format='PNG')
    return {'type':'image','mimeType':'image/png','data':base64.b64encode(out.getvalue()).decode()}


async def test_mcp_preview_is_sent_to_vision_after_tool_response(config):
    agent,store,mcp,llm,chat = setup(config,call('get_job',{'job_id':'job-1'}))
    async def capabilities(): return {'vision':True}
    llm.ensure_capabilities = capabilities
    async def result(name,args):
        return {'content':[{'type':'text','text':'{"job_id":"job-1","status":"completed"}'},preview()]}
    mcp.call = result
    agent.submit(chat,'生成結果を確認して')
    await agent.tasks[chat]
    messages = llm.requests[1]
    assert messages[-3]['role'] == 'tool'
    assert messages[-2]['role'] == 'user'
    assert messages[-2]['content'][1]['type'] == 'image_url'
    assert messages[-1]['role'] == 'user' and '現在の状態' in messages[-1]['content']
    assert '_internal' not in str(messages)
    assert 'data:image' not in str(store.messages(chat))
    store.db.close()


async def test_completed_generation_review_once_then_regeneration_needs_approval(config):
    agent,store,mcp,llm,chat = setup(config,call('generate_image',{'prompt':'corrected image'}))
    async def capabilities(): return {'vision':True}
    llm.ensure_capabilities = capabilities
    store.message(chat,{'role':'user','content':'猫の画像を生成して'})
    normalized = agent.media.normalize({'content':[{'type':'text','text':'{"job_id":"job-1","status":"completed"}'},preview()]})
    watch = {'chat':chat,'type':'job','id':'job-1','kind':''}
    agent.queue_review(watch,normalized)
    agent.queue_review(watch,normalized)
    assert store.db.execute('SELECT count(*) FROM reviews').fetchone()[0] == 1
    agent.start_reviews()
    task = agent.tasks[chat]
    a = await pending(agent,store,chat)
    assert not mcp.calls
    assert '品質確認' in llm.requests[0][-2]['content'][0]['text']      # [-1] は現在の状態
    agent.decide(chat,a['id'],False)
    await task
    assert not mcp.calls
    assert store.chat(chat)['status'] == 'idle'
    agent.start_reviews()
    assert store.db.execute("SELECT count(*) FROM reviews WHERE state='queued'").fetchone()[0] == 0
    store.db.close()


async def test_review_queued_while_user_is_busy(config):
    agent,store,mcp,llm,chat = setup(config)
    store.status(chat,'approval')
    agent.queue_review({'chat':chat,'type':'project','id':'mv-1','kind':'mv'},
        {'objects':[{'project_id':'mv-1','state':'completed'}],'text':'completed','assets':[]})
    agent.start_reviews()
    assert chat not in agent.tasks
    assert store.db.execute('SELECT state FROM reviews').fetchone()[0] == 'queued'
    store.db.close()


async def test_failed_model_review_is_not_marked_done(config):
    agent,store,mcp,llm,chat=setup(config)
    async def capabilities():return {'vision':True}
    async def fail(*args):raise RuntimeError('LLM unavailable')
    llm.ensure_capabilities=capabilities
    llm.complete=fail
    normalized=agent.media.normalize({'content':[{'type':'text','text':'{"job_id":"job-1","status":"completed"}'},preview()]})
    agent.queue_review({'chat':chat,'type':'job','id':'job-1','kind':''},normalized)
    agent.start_reviews()
    await agent.tasks[chat]
    assert store.db.execute('SELECT state FROM reviews').fetchone()[0]=='failed'
    assert store.chat(chat)['status']=='idle'
    store.db.close()
